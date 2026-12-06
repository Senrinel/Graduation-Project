"""
E5 端到端：以 E1–E4 的結論，從影片檔實際執行整條管線（解碼 → 前處理 → OCR → 清理與去重 →
Channel 1 斷詞與查字典），每支影片 1 次暖機 + 3 次正式計時。不使用快取。

時間預算比 R = 總耗時 ÷ 影片片段長度。Channel 2、3 的 R 以本實驗的 OCR 至去重耗時，
加上 E4 實測的該路線耗時估算（模型 temperature 0，輸出固定，不重複執行）。
品質指標取第 1 次正式執行的輸出：影格 CER、片段 F1、詞彙 F1。

輸出 results/E5/：runs.csv、per_video.csv、summary.csv
"""

from __future__ import annotations

import json
import statistics
import time

from lib.common import MIN_CONFIDENCE, RESULTS, level_mean, load_cues, load_decisions, log, videos, write_csv, \
    write_env
from lib.metrics import Segment, frame_cer, match_segments, vocab_scores

OUT = RESULTS / "E5"
RUNS = 3


def run_once(v: dict, cfg: dict, reader, tokenizer, dictionary):
    import cv2
    import torch

    from e4_tokenizer import build_subtitles, predicted_lemmas
    from src.frame_sampler.sampler import sample_frames
    from src.nlp.channels import run_channel1
    from src.nlp.stats import RunReportBuilder
    from src.nlp.text_cleaner import clean_ocr_text
    from src.preprocessing.pipeline import apply_mode
    from src.schemas import OCRResult

    t = {"decode": 0.0, "preprocess": 0.0, "ocr": 0.0, "dedup": 0.0, "tokenize_lookup": 0.0}
    frames, results = [], []
    t_start = time.perf_counter()
    cap = cv2.VideoCapture(v["path"])
    fps = cap.get(cv2.CAP_PROP_FPS)
    gen = sample_frames(cap, fps, sample_rate=cfg["fps"], start_sec=v["start"], end_sec=v["end"])
    while True:
        ta = time.perf_counter()
        frame = next(gen, None)
        tb = time.perf_counter()
        t["decode"] += tb - ta
        if frame is None:
            break
        image = apply_mode(frame.image, cfg["mode"])
        tc = time.perf_counter()
        raw = reader.readtext(image)
        if torch.cuda.is_available():
            torch.cuda.synchronize()
        td = time.perf_counter()
        t["preprocess"] += tc - tb
        t["ocr"] += td - tc
        rel = frame.timestamp_sec - v["start"]
        kept = [(box, text, conf) for box, text, conf in raw if conf >= MIN_CONFIDENCE]
        frames.append((rel, " ".join(text for _, text, _ in kept)))
        for box, text, conf in kept:
            cleaned = clean_ocr_text(text)
            if cleaned:
                results.append(OCRResult(frame_id=frame.frame_id, timestamp_sec=rel, text=cleaned,
                                         bbox=[[float(x), float(y)] for x, y in box], confidence=float(conf)))
    cap.release()

    ta = time.perf_counter()
    subtitles = build_subtitles(results, cfg["e3"])
    tb = time.perf_counter()
    builder = RunReportBuilder(channel="e5", video_id=v["id"])
    words = run_channel1(subtitles, cfg["engine"], dictionary, builder, tokenizer=tokenizer)
    tc = time.perf_counter()
    t["dedup"] = tb - ta
    t["tokenize_lookup"] = tc - tb
    t["total"] = tc - t_start
    return t, frames, subtitles, predicted_lemmas(words, cfg["engine"])


def main() -> None:
    from src.nlp.dictionary import DictionaryIndex
    from src.nlp.tokenizer import get_tokenizer
    from src.ocr.recognizer import get_reader

    dec = load_decisions()
    cfg = {"mode": dec["E1"]["mode"], "fps": dec["E2"]["fps"], "e3": dec["E3"], "engine": dec["E4"]["engine"]}
    vids = videos()
    write_env(OUT, {**cfg, "runs": RUNS})
    ref_vocab = json.loads((RESULTS / "E4" / "vocab_reference.json").read_text(encoding="utf-8"))
    e4_rows = _read_csv(RESULTS / "E4" / "per_video.csv")

    t0 = time.perf_counter()
    reader = get_reader()
    tokenizer = get_tokenizer(cfg["engine"])
    init_sec = time.perf_counter() - t0

    run_rows, per_video = [], []
    with DictionaryIndex() as dictionary:
        for v in vids:
            seg_len = v["end"] - v["start"]
            run_once(v, cfg, reader, tokenizer, dictionary)          # 暖機
            timings, first = [], None
            for n in range(1, RUNS + 1):
                t, frames, subtitles, content = run_once(v, cfg, reader, tokenizer, dictionary)
                timings.append(t)
                run_rows.append({"video": v["id"], "level": v["level"], "run": n, **t, "r": t["total"] / seg_len})
                if first is None:
                    first = (frames, subtitles, content)
            frames, subtitles, content = first
            cues = load_cues(v)
            cers = [c for c in (frame_cer(cues, ts, text) for ts, text in frames) if c is not None]
            seg = match_segments([Segment(s.start_time, s.end_time, s.text) for s in subtitles], cues)
            voc = vocab_scores([w.lemma for w in content], ref_vocab.get(v["id"], []))
            total = statistics.mean(x["total"] for x in timings)
            pre_llm = total - statistics.mean(x["tokenize_lookup"] for x in timings)
            row = {
                "video": v["id"], "level": v["level"], "frames": len(frames),
                "cer": statistics.mean(cers) if cers else None,
                "seg_precision": seg["precision"], "seg_recall": seg["recall"], "seg_f1": seg["f1"],
                "vocab_precision": voc["precision"], "vocab_recall": voc["recall"], "vocab_f1": voc["f1"],
                "total_sec": total, "total_sd": statistics.stdev(x["total"] for x in timings) if RUNS > 1 else 0.0,
                "r_ch1": total / seg_len,
            }
            for stage in ("decode", "preprocess", "ocr", "dedup", "tokenize_lookup"):
                row[f"{stage}_sec"] = statistics.mean(x[stage] for x in timings)
            for route in ("ch2", "ch3"):
                e4 = next((r for r in e4_rows if r["video"] == v["id"] and r["route"] == route), None)
                row[f"r_{route}"] = (pre_llm + float(e4["time_sec"])) / seg_len if e4 else None
            per_video.append(row)
            log(f"{v['id']}：R={row['r_ch1']:.3f}，CER {row['cer']:.3f}，片段 F1 {row['seg_f1']:.3f}，"
                f"詞彙 F1 {row['vocab_f1']:.3f}")

    write_csv(OUT / "runs.csv", run_rows)
    write_csv(OUT / "per_video.csv", per_video)
    summary = []
    for lv in (None, "easy", "medium", "hard"):
        row = {"level": lv or "all"}
        for key in ("cer", "seg_f1", "vocab_f1", "r_ch1", "r_ch2", "r_ch3", "decode_sec", "preprocess_sec",
                    "ocr_sec", "dedup_sec", "tokenize_lookup_sec", "total_sec"):
            row[key] = level_mean(per_video, key, lv)
        summary.append(row)
    summary.append({"level": "init_sec", "cer": init_sec})
    write_csv(OUT / "summary.csv", summary)
    log(f"E5 完成：全部平均 R(ch1)={summary[0]['r_ch1']:.3f}")


def _read_csv(path):
    import csv
    if not path.exists():
        return []
    with open(path, encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


if __name__ == "__main__":
    main()
