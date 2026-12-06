"""
E2 採樣率：以 E1 選定的前處理跑一次 6 FPS 主序列，其他採樣率 f = 6/k 取主序列的子集。

k ∈ {1, 2, 3, 4, 5, 6, 8, 10, 12, 18, 24} → f = 6, 3, 2, 1.5, 1.2, 1, 0.75, 0.6, 0.5, 0.33, 0.25 FPS。
每個 k 有 k 種起始相位（第 j 張開始每 k 張取一張），實測召回率取 k 種相位的平均，
對應理論值 min(1, d·f) 所假設的隨機起始相位。召回率在去重之前（影格層級）計算，不受 τ 影響。

輸出 results/E2/：per_video.csv、summary.csv、cue_durations.csv、e2_recall.png、decision.json
"""

from __future__ import annotations

import statistics

from lib.common import MASTER_FPS, RESULTS, level_mean, load_cues, load_decisions, log, save_decision, videos, \
    write_csv, write_env
from lib import ocr_cache
from lib.metrics import cue_recall, theoretical_recall

OUT = RESULTS / "E2"
KS = [1, 2, 3, 4, 5, 6, 8, 10, 12, 18, 24]
TARGET = 0.95          # 達到 6 FPS 召回率的 95%；時間預算比 R_OCR ≤ 1 為硬性條件
PRIMARY_LEVEL = "medium"


def main() -> None:
    e1 = load_decisions()["E1"]
    mode = e1["mode"]
    vids = videos()
    write_env(OUT, {"mode": mode, "master_fps": MASTER_FPS, "ks": KS})

    rows, durations = [], []
    for v in vids:
        cached = ocr_cache.ensure(v, mode, 1)
        cues = load_cues(v)
        durations.extend({"video": v["id"], "level": v["level"], "duration": c.end - c.start} for c in cues)
        frame_ms = statistics.mean(r["pre_ms"] + r["ocr_ms"] for r in cached.values())
        texts = {i: (r["t"], ocr_cache.frame_text(r)) for i, r in cached.items()}
        for k in KS:
            f = MASTER_FPS / k
            recalls = []
            for phase in range(k):
                frames = [texts[i] for i in sorted(texts) if i % k == phase]
                recalls.append(cue_recall(cues, frames))
            rows.append({
                "video": v["id"], "level": v["level"], "k": k, "fps": round(f, 4),
                "recall": statistics.mean(recalls),
                "recall_min_phase": min(recalls), "recall_max_phase": max(recalls),
                "theory": theoretical_recall(cues, f),
                "frame_ms": frame_ms,
                "r_ocr": f * frame_ms / 1000,      # 每秒影片需要的 OCR 秒數
            })
        log(f"{v['id']} 完成（{len(cues)} 句，每張 {frame_ms:.0f} ms）")
    write_csv(OUT / "per_video.csv", rows)
    write_csv(OUT / "cue_durations.csv", durations)

    summary = []
    for k in KS:
        rk = [r for r in rows if r["k"] == k]
        row = {"k": k, "fps": round(MASTER_FPS / k, 4)}
        for lv in (None, "easy", "medium", "hard"):
            s = "" if lv is None else f"_{lv}"
            row[f"recall{s}"] = level_mean(rk, "recall", lv)
            row[f"theory{s}"] = level_mean(rk, "theory", lv)
        row["r_ocr"] = level_mean(rk, "r_ocr")
        summary.append(row)
    write_csv(OUT / "summary.csv", summary)

    level = PRIMARY_LEVEL if any(v["level"] == PRIMARY_LEVEL for v in vids) else None
    key = "recall" if level is None else f"recall_{level}"
    top = summary[0][key]
    within_budget = [s for s in summary if s["r_ocr"] <= 1.0]
    if not within_budget:
        raise RuntimeError("所有採樣率的 OCR 時間預算比都 > 1")
    ok = [s for s in within_budget if s[key] >= TARGET * top]
    if ok:
        chosen = min(ok, key=lambda s: s["fps"])
        reason = (f"{level or '全部'}級召回率達 6 FPS 的 {TARGET:.0%}（{chosen[key]:.3f} ≥ {TARGET * top:.3f}）"
                  "且 OCR 時間預算比 ≤ 1 的最低採樣率")
    else:
        chosen = max(within_budget, key=lambda s: (s[key], -s["fps"]))
        reason = (f"OCR 時間預算比 ≤ 1 的採樣率中，沒有一個的{level or '全部'}級召回率達 6 FPS 的 {TARGET:.0%}"
                  f"（門檻 {TARGET * top:.3f}）；取預算內召回率最高者（{chosen[key]:.3f}）")
    decision = {"fps": chosen["fps"], "k": chosen["k"], "recall": chosen[key], "recall_at_6fps": top,
                "r_ocr": chosen["r_ocr"], "reason": reason}
    save_decision("E2", decision)
    log(f"E2 決定：{chosen['fps']} FPS — {decision['reason']}")
    _plot(summary, durations)


def _plot(summary: list, durations: list) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, axes = plt.subplots(1, 3, figsize=(13, 3.8))
    fps = [s["fps"] for s in summary]
    styles = {"easy": ("o", "0.7"), "medium": ("s", "0.4"), "hard": ("^", "0.0")}
    for lv, (m, c) in styles.items():
        axes[0].plot(fps, [s[f"recall_{lv}"] for s in summary], marker=m, color=c, label=f"{lv} measured")
        axes[0].plot(fps, [s[f"theory_{lv}"] for s in summary], linestyle="--", color=c, label=f"{lv} theory")
    axes[0].set_xscale("log")
    axes[0].set_xticks(fps, [f"{x:g}" for x in fps], fontsize=7)
    axes[0].set_xlabel("sampling rate (FPS)")
    axes[0].set_ylabel("cue recall")
    axes[0].legend(fontsize=7)
    axes[1].plot(fps, [s["r_ocr"] for s in summary], marker="o", color="black")
    axes[1].axhline(1.0, linestyle=":", color="0.5")
    axes[1].set_xscale("log")
    axes[1].set_xticks(fps, [f"{x:g}" for x in fps], fontsize=7)
    axes[1].set_xlabel("sampling rate (FPS)")
    axes[1].set_ylabel("OCR time / video time")
    for lv, (_, c) in styles.items():
        d = sorted(x["duration"] for x in durations if x["level"] == lv)
        if d:
            axes[2].plot(d, [i / len(d) for i in range(1, len(d) + 1)], color=c, label=lv)
    axes[2].set_xlabel("cue duration d (s)")
    axes[2].set_ylabel("cumulative fraction")
    axes[2].set_xlim(0, 8)
    axes[2].legend(fontsize=7)
    fig.tight_layout()
    fig.savefig(OUT / "e2_recall.png", dpi=200)


if __name__ == "__main__":
    main()
