"""
Phase 1：讀取本地影片，依採樣率輸出影格與 manifest.csv（frame_id, timestamp_sec, filename）。

    python scripts/run_phase1.py --video raw/001.mkv --sample-rate 1.0
    python scripts/run_phase1.py --video raw/001.mkv --out-dir data/output/001 --max-frames 20
"""

from __future__ import annotations

import argparse
import csv
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import cv2  # noqa: E402

from config.settings import SAMPLING  # noqa: E402
from src.frame_sampler.sampler import sample_frames  # noqa: E402
from src.video_io.loader import load_video  # noqa: E402


def run(video_path: str, out_dir: str, sample_rate: float, max_frames: int | None) -> Path:
    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    t0 = time.perf_counter()

    cap, meta = load_video(video_path)
    print(f"[Phase 1] {video_path}：{meta.fps:.3f} fps，{meta.width}x{meta.height}，{meta.duration_sec:.1f}s")
    expected = max_frames or max(1, int(meta.duration_sec * sample_rate))
    print(f"  以 {sample_rate} fps 取樣，預估 {expected} 張", flush=True)

    rows = []
    try:
        for frame in sample_frames(cap, meta.fps, sample_rate=sample_rate):
            filename = f"frame_{frame.frame_id:06d}.jpg"
            cv2.imwrite(str(out_path / filename), frame.image)
            rows.append({"frame_id": frame.frame_id, "timestamp_sec": round(frame.timestamp_sec, 3),
                         "filename": filename})
            if len(rows) % 50 == 0:
                print(f"  已取 {len(rows)} 張（{frame.timestamp_sec:.1f}s）", flush=True)
            if max_frames is not None and len(rows) >= max_frames:
                break
    finally:
        cap.release()

    manifest_path = out_path / "manifest.csv"
    with open(manifest_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=["frame_id", "timestamp_sec", "filename"])
        writer.writeheader()
        writer.writerows(rows)

    elapsed = time.perf_counter() - t0
    print(f"[完成] {len(rows)} 張，{elapsed:.2f}s → {manifest_path}")
    return manifest_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Phase 1：影格取樣")
    parser.add_argument("--video", required=True)
    parser.add_argument("--out-dir", default=None, help="預設 data/output/<影片檔名>/frames")
    parser.add_argument("--sample-rate", type=float, default=SAMPLING["rate_fps"])
    parser.add_argument("--max-frames", type=int, default=None)
    args = parser.parse_args()
    out_dir = args.out_dir or f"data/output/{Path(args.video).stem}/frames"
    run(args.video, out_dir, args.sample_rate, args.max_frames)


if __name__ == "__main__":
    main()
