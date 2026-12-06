"""
E4 斷詞與釋義路線：以 E3 決定的去重輸出為輸入，比較
Channel 1（Okt、Komoran、Kkma、Mecab-ko）、Channel 2（大型語言模型）、Channel 3（Mecab-ko + 模型補查）。

正確詞彙集合：把片段內的 CC 文字分別用四個斷詞器處理，取實詞原形，至少兩個斷詞器同意、
且字典查得到的詞，才算進正確集合（避免偏向任一斷詞器）。
指標：詞彙召回率、精確率、F1（以影片為單位的不重複詞集合）、實詞字典命中率、耗時。
另外每條路線隨機抽 100 個詞產生人工檢查表（manual_check_<路線>.csv）。

輸出 results/E4/：per_video.csv、summary.csv、vocab_reference.json、manual_check_*.csv、decision.json
"""

from __future__ import annotations

import json
import random
import time
from collections import Counter

from lib.common import RESULTS, level_mean, load_cues, load_decisions, log, save_decision, videos, write_csv, \
    write_env
from lib import ocr_cache
from lib.metrics import vocab_scores

OUT = RESULTS / "E4"
ENGINES = ["okt", "komoran", "kkma", "mecab"]
CONSENSUS = 2
MANUAL_N = 100
F1_TIE = 0.01


def reference_vocab(text_lines, tokenizers, dictionary) -> set:
    from src.nlp.text_cleaner import clean_ocr_text
    from src.nlp.tokenizer import content_word

    votes = Counter()
    for engine, tok in tokenizers.items():
        lemmas = set()
        for line in text_lines:
            for t in tok.tokenize(clean_ocr_text(line)):
                if content_word(engine, t.pos):
                    lemmas.add(t.dictionary_form)
        votes.update(lemmas)
    return {w for w, n in votes.items() if n >= CONSENSUS and dictionary.lookup(w)}


def build_subtitles(results, e3: dict):
    """依 E3 決定的方法去重；results 已清理過文字。"""
    from src.dedup.deduplicator import deduplicate, deduplicate_single_register
    from src.schemas import DedupedSubtitle

    if e3["method"] == "D0":
        return [DedupedSubtitle(text=r.text, start_time=r.timestamp_sec, end_time=r.timestamp_sec,
                                avg_confidence=r.confidence) for r in results]
    if e3["method"] == "D1":
        return deduplicate_single_register(results, max_gap_sec=e3["tau"])
    return deduplicate(results, max_gap_sec=e3["tau"], fuzzy_threshold=e3["fuzzy"])


def predicted_lemmas(words, engine: str | None) -> list:
    from src.nlp.tokenizer import content_word

    out = []
    for w in words:
        if w.source == "llm":
            out.append(w)
        elif content_word(engine, w.pos):
            out.append(w)
    return out


def main() -> None:
    from scripts.run_channel2 import make_client
    from src.nlp.channels import run_channel1, run_channel2, run_channel3
    from src.nlp.dictionary import DictionaryIndex
    from src.nlp.stats import RunReportBuilder
    from src.nlp.tokenizer import get_tokenizer

    from e3_dedup import ocr_results

    dec = load_decisions()
    mode, k = dec["E1"]["mode"], dec["E2"]["k"]
    vids = videos()
    write_env(OUT, {"mode": mode, "k": k, "dedup": dec["E3"], "consensus": CONSENSUS})

    tokenizers = {e: get_tokenizer(e) for e in ENGINES}
    client = make_client(*_llm_target())
    if not client.warmup():
        raise RuntimeError("Ollama 沒有回應，Channel 2、3 無法執行")

    rows, references, samples = [], {}, {}
    with DictionaryIndex() as dictionary:
        for v in vids:
            cues = load_cues(v)
            ref = reference_vocab([c.text for c in cues], tokenizers, dictionary)
            references[v["id"]] = sorted(ref)
            results = ocr_results(ocr_cache.load(v["id"], mode), k)
            subtitles = build_subtitles(results, dec["E3"])
            log(f"{v['id']}：{len(subtitles)} 句、正確詞彙 {len(ref)} 個")

            runs = [(f"ch1_{e}", e) for e in ENGINES] + [("ch2", None), ("ch3", "mecab")]
            for name, engine in runs:
                builder = RunReportBuilder(channel=name, video_id=v["id"])
                t0 = time.perf_counter()
                if name.startswith("ch1"):
                    words = run_channel1(subtitles, engine, dictionary, builder, tokenizer=tokenizers[engine])
                elif name == "ch2":
                    words = run_channel2(subtitles, client, dictionary, builder)
                else:
                    words = run_channel3(subtitles, client, dictionary, builder, engine="mecab",
                                         tokenizer=tokenizers["mecab"])
                elapsed = time.perf_counter() - t0
                content = predicted_lemmas(words, engine)
                scores = vocab_scores([w.lemma for w in content], ref)
                report = builder.build()
                rows.append({
                    "video": v["id"], "level": v["level"], "route": name, "subtitles": len(subtitles),
                    **scores,
                    "content_words": len(content),
                    "content_dict_hit": sum(w.dict_hit for w in content) / len(content) if content else 0.0,
                    "time_sec": elapsed,
                    "llm_calls": report.llm_call_count, "llm_failed_sentences": report.error_count,
                })
                samples.setdefault(name, []).extend(
                    {"video": v["id"], "subtitle": w.subtitle.text, "word": w.word, "lemma": w.lemma, "pos": w.pos,
                     "dict_hit": w.dict_hit,
                     "translation": w.llm_translation or (w.candidates[0].translation if w.candidates else "")}
                    for w in content)
                log(f"  {name}：F1 {scores['f1']:.3f}，{elapsed:.1f}s")

    write_csv(OUT / "per_video.csv", rows)
    (OUT / "vocab_reference.json").write_text(json.dumps(references, ensure_ascii=False, indent=1), encoding="utf-8")
    rng = random.Random(0)
    for name, items in samples.items():
        pick = rng.sample(items, min(MANUAL_N, len(items)))
        for p in pick:
            p["斷詞正確(Y/N)"] = ""
            p["原形正確(Y/N)"] = ""
            p["釋義符合句意(Y/N)"] = ""
        write_csv(OUT / f"manual_check_{name}.csv", pick)

    summary = []
    for name in [r["route"] for r in rows[:len(ENGINES) + 2]]:
        rs = [r for r in rows if r["route"] == name]
        row = {"route": name}
        for key in ("f1", "precision", "recall", "content_dict_hit", "time_sec"):
            row[key] = level_mean(rs, key)
        for lv in ("easy", "medium", "hard"):
            row[f"f1_{lv}"] = level_mean(rs, "f1", lv)
        row["time_per_subtitle_ms"] = (sum(r["time_sec"] for r in rs) / max(1, sum(r["subtitles"] for r in rs))) * 1000
        row["llm_failed_sentences"] = sum(r["llm_failed_sentences"] for r in rs)
        summary.append(row)
    write_csv(OUT / "summary.csv", summary)

    ch1 = [s for s in summary if s["route"].startswith("ch1")]
    best = max(s["f1"] for s in ch1)
    chosen = min([s for s in ch1 if best - s["f1"] < F1_TIE], key=lambda s: s["time_sec"])
    decision = {"engine": chosen["route"].removeprefix("ch1_"), "f1": chosen["f1"],
                "reason": f"Channel 1 中 F1 與最高者（{best:.3f}）差距 < {F1_TIE:.0%} 者取耗時最短；"
                          "人工檢查表完成後可再確認",
                "routes": {s["route"]: {"f1": s["f1"], "time_sec": s["time_sec"]} for s in summary}}
    save_decision("E4", decision)
    log(f"E4 決定：{decision['engine']}")


def _llm_target():
    from config.settings import LLM_CONFIG
    return LLM_CONFIG["default_model"], LLM_CONFIG["base_url"]


if __name__ == "__main__":
    main()
