"""
三條斷詞與釋義路線的共用實作。scripts/run_channel*.py、網頁後端與實驗腳本都呼叫這裡。

- Channel 1：本地斷詞器（Okt、Komoran、Kkma、Mecab-ko）→ 查字典
- Channel 2：大型語言模型修正錯字、斷詞、還原辭典形並給出依句意的釋義 → 再查字典取例句
- Channel 3：Mecab-ko 斷詞 → 查字典；查不到的片段請大型語言模型推測正確詞彙後再查一次

三條路線的輸入都是去重後的字幕，輸出都是 ChannelWord 列表，方便用相同指標比較。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

from config.settings import LLM_CONFIG
from src.dedup.deduplicator import deduplicate
from src.nlp.dictionary import DictionaryIndex
from src.nlp.llm_annotator import annotate_batch
from src.nlp.llm_fallback import clear_fallback_cache, guess_word
from src.nlp.stats import RunReportBuilder
from src.nlp.text_cleaner import clean_ocr_text
from src.nlp.tokenizer import get_tokenizer
from src.schemas import DedupedSubtitle, DictionaryCandidate, ExportRecord, OCRResult


@dataclass
class ChannelWord:
    subtitle: DedupedSubtitle
    word: str
    pos: str
    lemma: str
    candidates: List[DictionaryCandidate] = field(default_factory=list)
    llm_translation: str = ""
    source: str = "dictionary"   # dictionary / llm / llm_fallback

    @property
    def dict_hit(self) -> bool:
        return bool(self.candidates)


def prepare_subtitles(raw_results: List[OCRResult], builder: Optional[RunReportBuilder] = None) -> List[DedupedSubtitle]:
    """清理 OCR 文字（只留韓文）後去重。"""
    def _do():
        cleaned = []
        for r in raw_results:
            text = clean_ocr_text(r.text)
            if text:
                cleaned.append(r.model_copy(update={"text": text}))
        return deduplicate(cleaned)

    if builder is None:
        return _do()
    with builder.time_module("clean_dedup"):
        return _do()


def _lookup(dictionary: DictionaryIndex, primary: str, fallback: str) -> List[DictionaryCandidate]:
    candidates = dictionary.lookup(primary)
    if not candidates and fallback and fallback != primary:
        candidates = dictionary.lookup(fallback)
    return candidates


def run_channel1(subtitles: List[DedupedSubtitle], engine: str, dictionary: DictionaryIndex,
                 builder: RunReportBuilder, tokenizer=None) -> List[ChannelWord]:
    if tokenizer is None:
        with builder.time_module("tokenizer_init"):
            tokenizer = get_tokenizer(engine)
    words: List[ChannelWord] = []
    for subtitle in subtitles:
        with builder.time_module("tokenize"):
            tokens = tokenizer.tokenize(subtitle.text)
        for token in tokens:
            with builder.time_module("dict_lookup"):
                candidates = _lookup(dictionary, token.dictionary_form, token.word)
            builder.record_word(dict_hit=bool(candidates))
            words.append(ChannelWord(subtitle, token.word, token.pos, token.dictionary_form, candidates))
    return words


def run_channel2(subtitles: List[DedupedSubtitle], client, dictionary: DictionaryIndex,
                 builder: RunReportBuilder, batch_size: Optional[int] = None) -> List[ChannelWord]:
    size = batch_size or LLM_CONFIG["batch_size"]
    stats: dict = {}
    # 同一段文字只送模型一次（字幕中斷後再出現會被去重拆成兩筆）；temperature 0，結果相同
    unique = list(dict.fromkeys(s.text for s in subtitles))
    annotated: dict = {}
    for start in range(0, len(unique), size):
        batch = unique[start:start + size]
        with builder.time_module("llm_call"):
            annotated.update(zip(batch, annotate_batch(client, batch, stats)))
        print(f"  [Channel 2] {min(start + size, len(unique))}/{len(unique)} 句", flush=True)

    words: List[ChannelWord] = []
    for subtitle in subtitles:
        result = annotated[subtitle.text]
        if result is None:
            builder.record_error()
            continue
        for w in result.words:
            lemma = (w.lemma or w.word).strip()
            if not lemma:
                continue
            with builder.time_module("dict_lookup"):
                candidates = _lookup(dictionary, lemma, w.word.strip())
            builder.record_word(dict_hit=bool(candidates))
            words.append(ChannelWord(subtitle, w.word, w.pos, lemma, candidates,
                                     llm_translation=w.translation, source="llm"))
    builder.record_llm_call(count=stats.get("calls", 0))
    return words


def run_channel3(subtitles: List[DedupedSubtitle], client, dictionary: DictionaryIndex,
                 builder: RunReportBuilder, engine: str = "mecab", tokenizer=None) -> List[ChannelWord]:
    if tokenizer is None:
        with builder.time_module("tokenizer_init"):
            tokenizer = get_tokenizer(engine)
    clear_fallback_cache()
    words: List[ChannelWord] = []
    for subtitle in subtitles:
        with builder.time_module("tokenize"):
            tokens = tokenizer.tokenize(subtitle.text)
        for token in tokens:
            with builder.time_module("dict_lookup"):
                candidates = _lookup(dictionary, token.dictionary_form, token.word)
            lemma, source = token.dictionary_form, "dictionary"
            if not candidates:
                with builder.time_module("llm_fallback"):
                    guessed = guess_word(client, subtitle.text, token.word)
                if guessed:
                    with builder.time_module("dict_lookup"):
                        candidates = dictionary.lookup(guessed)
                    if candidates:
                        lemma, source = guessed, "llm_fallback"
                builder.record_llm_call(fallback_success=bool(candidates))
            builder.record_word(dict_hit=bool(candidates))
            words.append(ChannelWord(subtitle, token.word, token.pos, lemma, candidates, source=source))
    return words


def to_export_records(words: List[ChannelWord], channel: str, engine: str = "") -> List[ExportRecord]:
    """
    轉成匯出列。字典有結果時每個詞義一列；Channel 2 字典查不到時，以模型釋義輸出一列。
    備註欄的「字幕 起s-訖s」格式由 src/api/results_reader.py 解析，不可更改。
    """
    records: List[ExportRecord] = []
    for w in words:
        span = f"字幕 {w.subtitle.start_time:.1f}s-{w.subtitle.end_time:.1f}s"
        prefix = f"通道={channel}｜" + (f"引擎={engine}｜" if engine else "") + f"詞性={w.pos}｜"
        if w.source == "llm_fallback":
            prefix += "LLM fallback 命中｜"
        if w.candidates:
            for c in w.candidates:
                translation = c.translation
                if w.source == "llm" and w.llm_translation:
                    translation = w.llm_translation
                records.append(ExportRecord(
                    原文=c.written_form, 中文=translation, 詞性=c.part_of_speech, 例句=c.example,
                    備註=f"{prefix}同形詞{c.homonym_number}‧詞義{c.sense_num}｜{span}",
                ))
                if w.source == "llm":
                    break  # 模型已依句意選定釋義，不再列出其他詞義
        elif w.source == "llm":
            records.append(ExportRecord(
                原文=w.lemma, 中文=w.llm_translation, 詞性=w.pos, 例句="",
                備註=f"{prefix}字典未收錄｜{span}",
            ))
    return records


def finish_run(records: List[ExportRecord], builder: RunReportBuilder, out_dir: str, channel_name: str):
    """寫出 export.csv 與 stats/<channel>_report.csv，印出摘要。"""
    from src.export.csv_exporter import export_csv

    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    export_path = out_path / "export.csv"
    with builder.time_module("write_output"):
        export_csv(records, export_path)
    report = builder.build()
    stats_path = out_path.parent / "stats" / f"{channel_name}_report.csv"
    RunReportBuilder.write_csv(report, str(stats_path))
    print(f"[完成] {channel_name}：{report.total_time_sec:.2f}s，詞彙 {report.word_count_total}，"
          f"字典命中 {report.dict_hit_rate:.1%}，LLM 呼叫 {report.llm_call_count}，輸出 {len(records)} 列")
    print(f"  {export_path}")
    return report
