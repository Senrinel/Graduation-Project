"""
文字辨識：EasyOCR（CRAFT 偵測文字區域、CRNN 辨識文字）。

Reader 初始化要載入模型，成本高，整個行程只建立一次。有可用的 CUDA GPU 時使用 GPU。
"""

from __future__ import annotations

from typing import Optional

import easyocr

from config.settings import OCR_CONFIG
from src.ocr.gpu_check import detect_compute_device
from src.schemas import OCRResult, PreprocessedFrame

_reader: "easyocr.Reader | None" = None
_use_gpu: Optional[bool] = None


def get_reader() -> "easyocr.Reader":
    global _reader, _use_gpu
    if _reader is None:
        if _use_gpu is None:
            _use_gpu, _, _ = detect_compute_device(verbose=True)
        device = "GPU (CUDA)" if _use_gpu else "CPU"
        print(f"[OCR] 初始化 EasyOCR（語言 {OCR_CONFIG['languages']}，裝置 {device}）")
        _reader = easyocr.Reader(OCR_CONFIG["languages"], gpu=_use_gpu)
    return _reader


def recognize_image(
    image,
    frame_id: int,
    timestamp_sec: float,
    min_confidence: Optional[float] = None,
) -> list[OCRResult]:
    """辨識一張影像。min_confidence 為 None 時使用設定檔的門檻；傳 0 則保留全部結果。"""
    threshold = OCR_CONFIG["min_confidence"] if min_confidence is None else min_confidence
    results = []
    for bbox, text, confidence in get_reader().readtext(image):
        if confidence < threshold:
            continue
        results.append(OCRResult(
            frame_id=frame_id,
            timestamp_sec=timestamp_sec,
            text=text,
            bbox=[[float(v) for v in point] for point in bbox],
            confidence=float(confidence),
        ))
    return results


def recognize(pframe: PreprocessedFrame) -> list[OCRResult]:
    """辨識一張前處理後的影格，回傳信心分數不低於門檻的所有文字區塊。"""
    return recognize_image(pframe.roi_image, pframe.frame_id, pframe.timestamp_sec)
