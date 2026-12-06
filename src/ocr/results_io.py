"""讀取 OCR 階段輸出的 ocr_results.csv。"""

from __future__ import annotations

import ast
import csv
from typing import List

from src.schemas import OCRResult


def load_ocr_results(csv_path: str) -> List[OCRResult]:
    """讀取欄位為 frame_id, timestamp_sec, text, bbox, confidence 的 CSV，依時間排序回傳。"""
    results = []
    with open(csv_path, encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            results.append(OCRResult(
                frame_id=int(row["frame_id"]),
                timestamp_sec=float(row["timestamp_sec"]),
                text=row["text"],
                bbox=ast.literal_eval(row["bbox"]),
                confidence=float(row["confidence"]),
            ))
    results.sort(key=lambda r: r.timestamp_sec)
    return results
