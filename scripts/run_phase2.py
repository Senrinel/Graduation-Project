"""
Phase 2：對 Phase 1 的影格做前處理，輸出到 <out-dir>/denoise_on 或 denoise_off（含 manifest.csv）。

    python scripts/run_phase2.py --frames-dir data/output/001/frames
    python scripts/run_phase2.py --frames-dir data/output/001/frames --denoise both
"""

from __future__ import annotations

import argparse
import csv
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import cv2  # noqa: E402

from config.settings import ROI_OVERRIDES  # noqa: E402
from src.preprocessing.pipeline import preprocess  # noqa: E402
from src.schemas import Frame  # noqa: E402


def _process(frames_dir: Path, out_dir: Path, roi: dict | None, denoise: bool) -> tuple[Path, int, float]:
    out_dir.mkdir(parents=True, exist_ok=True)
    with open(frames_dir / "manifest.csv", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))

    out_rows = []
    t0 = time.perf_counter()
    for row in rows:
        image = cv2.imread(str(frames_dir / row["filename"]))
        if image is None:
            print(f"  [警告] 無法讀取 {row['filename']}，略過", flush=True)
            continue
        frame = Frame(frame_id=int(row["frame_id"]), timestamp_sec=float(row["timestamp_sec"]), image=image)
        pframe = preprocess(frame, roi=roi, denoise=denoise)
        filename = f"processed_{pframe.frame_id:06d}.png"
        cv2.imwrite(str(out_dir / filename), pframe.roi_image)
        out_rows.append({"frame_id": pframe.frame_id, "timestamp_sec": round(pframe.timestamp_sec, 3),
                         "filename": filename})
    elapsed = time.perf_counter() - t0

    manifest = out_dir / "manifest.csv"
    with open(manifest, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=["frame_id", "timestamp_sec", "filename"])
        writer.writeheader()
        writer.writerows(out_rows)
    return manifest, len(out_rows), elapsed


def run(frames_dir: str, out_dir: str, roi_override_key: str | None = None, denoise_mode: str = "off") -> list[Path]:
    """denoise_mode："off"、"on" 或 "both"（兩種都輸出）。"""
    in_path = Path(frames_dir)
    if not (in_path / "manifest.csv").exists():
        raise FileNotFoundError(f"找不到 Phase 1 manifest：{in_path / 'manifest.csv'}")

    roi = ROI_OVERRIDES.get(roi_override_key) if roi_override_key else None
    if roi_override_key and roi is None:
        print(f"[警告] ROI_OVERRIDES 沒有 '{roi_override_key}'，改用全畫面")

    results = []
    for denoise in {"both": [True, False], "on": [True], "off": [False]}[denoise_mode]:
        tag = "denoise_on" if denoise else "denoise_off"
        manifest, n, elapsed = _process(in_path, Path(out_dir) / tag, roi, denoise)
        print(f"[Phase 2 / {tag}] {n} 張，{elapsed:.2f}s（{elapsed / max(n, 1) * 1000:.1f} ms/張）→ {manifest}")
        results.append(manifest)
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description="Phase 2：影像前處理")
    parser.add_argument("--frames-dir", required=True)
    parser.add_argument("--out-dir", default=None, help="預設 <frames-dir>/../processed")
    parser.add_argument("--roi-override", default=None, help="config.ROI_OVERRIDES 的 key")
    parser.add_argument("--denoise", choices=["both", "on", "off"], default="off")
    args = parser.parse_args()
    out_dir = args.out_dir or str(Path(args.frames_dir).parent / "processed")
    run(args.frames_dir, out_dir, args.roi_override, args.denoise)


if __name__ == "__main__":
    main()
