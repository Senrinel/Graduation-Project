"""
E3 時序去重：使用 E2 主序列中 E2 選定採樣率的子集（不重跑 OCR）。

D0 不去重（每筆 OCR 結果各自成為一個片段）
D1 單一暫存器逐影格比對（舊方法）
D2 雜湊表多群組、完全相同字串（現行方法）
D3 D2 + 模糊比對（正規化編輯距離相似度 ≥ 0.8）
τ ∈ {0.5, 1, 1.5, 2, 3} 秒，只測 τ ≥ 取樣間隔的組合。去重前先做與正式管線相同的文字清理（只留韓文）。

輸出 results/E3/：per_video.csv、summary.csv、same_frame_dups.csv、decision.json
"""

from __future__ import annotations

import time
from collections import Counter

from lib.common import MASTER_FPS, MIN_CONFIDENCE, RESULTS, level_mean, load_cues, load_decisions, log, \
    save_decision, videos, write_csv, write_env
from lib import ocr_cache
from lib.metrics import Segment, match_segments

OUT = RESULTS / "E3"
TAUS = [0.5, 1.0, 1.5, 2.0, 3.0]
FUZZY = 0.8
SIMPLICITY = {"D0": 0, "D1": 1, "D2": 2, "D3": 3}
F1_TIE = 0.01


def ocr_results(cached: dict, k: int, phase: int = 0):
    from src.nlp.text_cleaner import clean_ocr_text
    from src.schemas import OCRResult

    out = []
    for r in ocr_cache.subset(cached, k, phase):
        for d in ocr_cache.detections(r, MIN_CONFIDENCE):
            text = clean_ocr_text(d["text"])
            if text:
                out.append(OCRResult(frame_id=r["i"], timestamp_sec=r["t"], text=text,
                                     bbox=d["box"], confidence=d["conf"]))
    return out


def run_method(method: str, results, tau: float | None):
    from src.dedup.deduplicator import deduplicate, deduplicate_single_register

    if method == "D0":
        return [Segment(r.timestamp_sec, r.timestamp_sec, r.text) for r in results]
    if method == "D1":
        subs = deduplicate_single_register(results, max_gap_sec=tau)
    elif method == "D2":
        subs = deduplicate(results, max_gap_sec=tau, fuzzy_threshold=0.0)
    else:
        subs = deduplicate(results, max_gap_sec=tau, fuzzy_threshold=FUZZY)
    return [Segment(s.start_time, s.end_time, s.text) for s in subs]


def configs(interval: float):
    yield "D0", None
    for m in ("D1", "D2", "D3"):
        for tau in TAUS:
            if tau + 1e-9 >= interval:
                yield m, tau


def main() -> None:
    dec = load_decisions()
    mode, k = dec["E1"]["mode"], dec["E2"]["k"]
    interval = k / MASTER_FPS
    vids = videos()
    write_env(OUT, {"mode": mode, "k": k, "fps": MASTER_FPS / k, "taus": TAUS, "fuzzy": FUZZY})

    rows, dups = [], []
    for v in vids:
        cached = ocr_cache.load(v["id"], mode)
        cues = load_cues(v)
        results = ocr_results(cached, k)
        per_frame = Counter((r.frame_id, r.text) for r in results)
        dups.append({"video": v["id"], "level": v["level"], "detections": len(results),
                     "same_frame_duplicates": sum(c - 1 for c in per_frame.values() if c > 1)})
        for method, tau in configs(interval):
            t0 = time.perf_counter()
            segs = run_method(method, results, tau)
            elapsed = (time.perf_counter() - t0) * 1000
            m = match_segments(segs, cues)
            rows.append({"video": v["id"], "level": v["level"], "method": method, "tau": tau,
                         "dedup_ms": elapsed, **m})
        log(f"{v['id']}：{len(results)} 筆偵測")
    write_csv(OUT / "per_video.csv", rows)
    write_csv(OUT / "same_frame_dups.csv", dups)

    summary = []
    for method, tau in configs(interval):
        rs = [r for r in rows if r["method"] == method and r["tau"] == tau]
        row = {"method": method, "tau": tau}
        for key in ("f1", "precision", "recall", "fragmentation", "boundary_error", "segments", "dedup_ms"):
            row[key] = level_mean(rs, key)
        for lv in ("easy", "medium", "hard"):
            row[f"f1_{lv}"] = level_mean(rs, "f1", lv)
        summary.append(row)
    write_csv(OUT / "summary.csv", summary)

    best_f1 = max(s["f1"] for s in summary)
    tied = [s for s in summary if best_f1 - s["f1"] < F1_TIE]
    chosen = min(tied, key=lambda s: (SIMPLICITY[s["method"]], s["tau"] or 0))
    decision = {"method": chosen["method"], "tau": chosen["tau"], "fuzzy": FUZZY if chosen["method"] == "D3" else 0.0,
                "f1": chosen["f1"], "best_f1": best_f1,
                "reason": f"F1 與最高者（{best_f1:.3f}）差距 < {F1_TIE:.0%} 的組合中，方法最簡單、τ 最小者"}
    save_decision("E3", decision)
    log(f"E3 決定：{chosen['method']} τ={chosen['tau']} — F1 {chosen['f1']:.3f}")


if __name__ == "__main__":
    main()
