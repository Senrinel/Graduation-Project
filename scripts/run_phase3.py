"""
Phase 3：對 Phase 2 的影像執行 EasyOCR，輸出 ocr_results.csv。

    python scripts/run_phase3.py --processed-dir data/output/001/processed/denoise_off
"""

from __future__ import annotations

import argparse
import csv
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.ocr.gpu_check import detect_compute_device  # noqa: E402

FIELDNAMES = ["frame_id", "timestamp_sec", "text", "bbox", "confidence"]


def run(processed_dir: str, out_dir: str) -> Path:
    import cv2

    from src.ocr.recognizer import get_reader, recognize
    from src.schemas import PreprocessedFrame

    in_path = Path(processed_dir)
    if not (in_path / "manifest.csv").exists():
        raise FileNotFoundError(f"找不到 Phase 2 manifest：{in_path / 'manifest.csv'}")
    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)

    # 模型載入與逐張辨識分開計時
    t0 = time.perf_counter()
    get_reader()
    t_init = time.perf_counter() - t0

    with open(in_path / "manifest.csv", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))

    results, n_frames = [], 0
    t0 = time.perf_counter()
    for idx, row in enumerate(rows, 1):
        image = cv2.imread(str(in_path / row["filename"]), cv2.IMREAD_UNCHANGED)
        if image is None:
            print(f"  [警告] 無法讀取 {row['filename']}，略過", flush=True)
            continue
        pframe = PreprocessedFrame(frame_id=int(row["frame_id"]), timestamp_sec=float(row["timestamp_sec"]),
                                   roi_image=image)
        results.extend(r.model_dump() for r in recognize(pframe))
        n_frames += 1
        if idx % 25 == 0 or idx == len(rows):
            print(f"  OCR {idx}/{len(rows)}", flush=True)
    t_loop = time.perf_counter() - t0

    out_csv = out_path / "ocr_results.csv"
    with open(out_csv, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDNAMES)
        writer.writeheader()
        writer.writerows(results)

    print(f"[完成] {n_frames} 張影格，{len(results)} 筆文字；模型載入 {t_init:.2f}s，"
          f"辨識 {t_loop:.2f}s（{t_loop / max(n_frames, 1) * 1000:.1f} ms/張）→ {out_csv}")
    return out_csv


def main() -> None:
    parser = argparse.ArgumentParser(description="Phase 3：EasyOCR 文字辨識")
    parser.add_argument("--processed-dir", required=True)
    parser.add_argument("--out-dir", default=None, help="預設 <processed-dir>/../../ocr")
    args = parser.parse_args()
    detect_compute_device(verbose=True)
    out_dir = args.out_dir or str(Path(args.processed_dir).parent.parent / "ocr")
    run(args.processed_dir, out_dir)


if __name__ == "__main__":
    main()
