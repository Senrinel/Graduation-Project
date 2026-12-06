"""
E1 影像前處理消融：P0 原始、P1 灰階、P2 灰階+CLAHE、P3 P2+去雜訊、P4 Otsu 二值化。
1 FPS、全畫面、不去重，直接以每張影格的 OCR 結果比對 CC。

輸出 results/E1/：per_frame.csv、per_video.csv、summary.csv、bootstrap.csv、decision.json
"""

from __future__ import annotations

import statistics

from lib.common import MIN_CONFIDENCE, MODES, RESULTS, level_mean, load_cues, log, save_decision, save_offsets, \
    videos, write_csv, write_env
from lib import ocr_cache
from lib.metrics import bootstrap_diff, extra_char_ratio, frame_cer

OUT = RESULTS / "E1"
STEP = 6                     # 1 FPS
OFFSET_MODE = "P2"
OFFSETS = [round(x * 0.1, 1) for x in range(-10, 11)]
COST_RATIO = 1.2             # 貴 20% 以上才需要證明值得
MIN_GAIN = 0.01              # CER 至少降 1 個百分點


def estimate_offset(video: dict, recs: list) -> float:
    """在 ±1 秒內找出讓平均 CER 最低的整體時間偏移。"""
    best, best_cer = 0.0, float("inf")
    for off in OFFSETS:
        cues = load_cues(video, offset=off)
        vals = [frame_cer(cues, r["t"], ocr_cache.frame_text(r)) for r in recs]
        vals = [v for v in vals if v is not None]
        if vals:
            m = statistics.mean(vals)
            if m < best_cer - 1e-9:
                best, best_cer = off, m
    return best


def main() -> None:
    vids = videos()
    write_env(OUT, {"step": STEP, "modes": MODES, "min_confidence": MIN_CONFIDENCE})
    caches = {}
    for v in vids:
        for code, mode in MODES.items():
            caches[(v["id"], code)] = ocr_cache.ensure(v, mode, STEP)

    offsets = {}
    for v in vids:
        recs = ocr_cache.subset(caches[(v["id"], OFFSET_MODE)], STEP)
        offsets[v["id"]] = estimate_offset(v, recs)
        log(f"{v['id']} 時間偏移 {offsets[v['id']]:+.1f}s")
    save_offsets(offsets)

    per_frame, per_video = [], []
    for v in vids:
        cues = load_cues(v)
        for code in MODES:
            recs = ocr_cache.subset(caches[(v["id"], code)], STEP)
            cers, extra, total = [], 0, 0
            for r in recs:
                dets = [d["text"] for d in ocr_cache.detections(r)]
                c = frame_cer(cues, r["t"], " ".join(dets))
                e, t = extra_char_ratio(cues, r["t"], dets)
                extra += e
                total += t
                if c is not None:
                    cers.append(c)
                per_frame.append({"video": v["id"], "level": v["level"], "mode": code, "i": r["i"], "t": r["t"],
                                  "cer": c, "pre_ms": r["pre_ms"], "ocr_ms": r["ocr_ms"]})
            per_video.append({
                "video": v["id"], "level": v["level"], "mode": code,
                "frames": len(recs), "frames_with_cue": len(cers),
                "cer": statistics.mean(cers) if cers else None,
                "extra_ratio": extra / total if total else 0.0,
                "pre_ms": statistics.mean(r["pre_ms"] for r in recs),
                "ocr_ms": statistics.mean(r["ocr_ms"] for r in recs),
            })
    write_csv(OUT / "per_frame.csv", per_frame)
    write_csv(OUT / "per_video.csv", per_video)

    summary = []
    for code, mode in MODES.items():
        rows = [r for r in per_video if r["mode"] == code]
        row = {"mode": code, "name": mode}
        for lv in (None, "easy", "medium", "hard"):
            suffix = "" if lv is None else f"_{lv}"
            row[f"cer{suffix}"] = level_mean(rows, "cer", lv)
        row["extra_ratio"] = level_mean(rows, "extra_ratio")
        row["pre_ms"] = level_mean(rows, "pre_ms")
        row["ocr_ms"] = level_mean(rows, "ocr_ms")
        row["total_ms"] = row["pre_ms"] + row["ocr_ms"]
        summary.append(row)
    write_csv(OUT / "summary.csv", summary)

    # 成對 bootstrap：以影格為單位，比較每個模式與 CER 最低者
    by_mode = {}
    for r in per_frame:
        if r["cer"] is not None:
            by_mode.setdefault(r["mode"], {})[(r["video"], r["i"])] = r["cer"]
    best = min(summary, key=lambda s: s["cer"])
    boot = []
    for s in summary:
        if s["mode"] == best["mode"]:
            continue
        keys = sorted(set(by_mode[s["mode"]]) & set(by_mode[best["mode"]]))
        diff, lo, hi = bootstrap_diff([by_mode[s["mode"]][k] for k in keys], [by_mode[best["mode"]][k] for k in keys])
        better = sum(1 for v in vids
                     if next(r["cer"] for r in per_video if r["video"] == v["id"] and r["mode"] == best["mode"]) <
                     next(r["cer"] for r in per_video if r["video"] == v["id"] and r["mode"] == s["mode"]))
        boot.append({"mode": s["mode"], "vs": best["mode"], "cer_diff": diff, "ci_low": lo, "ci_high": hi,
                     "frames": len(keys), "videos_best_better": better})
    write_csv(OUT / "bootstrap.csv", boot)

    # 採用規則：候選為平均 CER 最低者；若有耗時不到候選 1/1.2 的較便宜方案，
    # 候選必須比其中 CER 最低者再降 ≥ 1 個百分點且信賴區間不跨 0，否則採用較便宜者
    chosen, reason = best, "平均 CER 最低"
    cheaper = [s for s in summary if s["total_ms"] * COST_RATIO < best["total_ms"]]
    if cheaper:
        alt = min(cheaper, key=lambda s: s["cer"])
        b = next(x for x in boot if x["mode"] == alt["mode"])
        if not (b["cer_diff"] >= MIN_GAIN and b["ci_low"] > 0):
            chosen = alt
            reason = (f"{best['mode']} CER 最低但耗時為 {alt['mode']} 的 {best['total_ms'] / alt['total_ms']:.2f} 倍，"
                      f"CER 只低 {b['cer_diff'] * 100:.2f} 個百分點（95% CI {b['ci_low'] * 100:.2f}～{b['ci_high'] * 100:.2f}），"
                      f"未達採用條件，改用較便宜的 {alt['mode']}")
    decision = {"mode_code": chosen["mode"], "mode": MODES[chosen["mode"]], "cer": chosen["cer"],
                "reason": reason, "offsets": offsets}
    save_decision("E1", decision)
    log(f"E1 決定：{chosen['mode']}（{MODES[chosen['mode']]}）— {reason}")
    _plot(summary)


def _plot(summary: list) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    labels = [f"{s['mode']}\n{s['name']}" for s in summary]
    fig, axes = plt.subplots(1, 2, figsize=(10, 3.6))
    x = range(len(summary))
    width = 0.25
    for k, lv in enumerate(("easy", "medium", "hard")):
        axes[0].bar([i + (k - 1) * width for i in x], [s[f"cer_{lv}"] * 100 for s in summary], width,
                    label=lv, color=["0.85", "0.55", "0.2"][k], edgecolor="black")
    axes[0].set_xticks(list(x), labels, fontsize=8)
    axes[0].set_ylabel("CER (%)")
    axes[0].legend(fontsize=8)
    axes[1].bar(list(x), [s["pre_ms"] for s in summary], color="0.8", edgecolor="black", label="preprocess")
    axes[1].bar(list(x), [s["ocr_ms"] for s in summary], bottom=[s["pre_ms"] for s in summary],
                color="0.4", edgecolor="black", label="OCR")
    axes[1].set_xticks(list(x), labels, fontsize=8)
    axes[1].set_ylabel("ms / frame")
    axes[1].legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(OUT / "e1_preprocess.png", dpi=200)


if __name__ == "__main__":
    main()
