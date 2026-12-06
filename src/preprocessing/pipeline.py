"""
影像前處理：把原始影格轉成送進 OCR 的影像。

可選模式（PREPROCESS_PARAMS["mode"]）：
- raw：不處理，直接送彩色影像
- gray：灰階
- clahe：灰階後以 CLAHE（限制對比自適應直方圖均衡）強化對比
- clahe_denoise：clahe 後再做非局部平均去雜訊
- otsu：灰階後以 Otsu 法二值化
"""

from __future__ import annotations

from typing import Optional

import cv2

from config.settings import PREPROCESS_PARAMS
from src.schemas import Frame, PreprocessedFrame

MODES = ("raw", "gray", "clahe", "clahe_denoise", "otsu")


def _resolve_roi_pixels(roi_frac: dict, width: int, height: int) -> tuple[int, int, int, int]:
    """把 0~1 相對比例的 ROI 轉成像素座標，並限制在畫面內。"""
    x = max(0, min(int(round(roi_frac["x"] * width)), width - 1))
    y = max(0, min(int(round(roi_frac["y"] * height)), height - 1))
    w = max(1, min(int(round(roi_frac["w"] * width)), width - x))
    h = max(1, min(int(round(roi_frac["h"] * height)), height - y))
    return x, y, w, h


def resolve_mode(mode: Optional[str] = None, denoise: Optional[bool] = None) -> str:
    """決定實際使用的模式。denoise 參數保留給舊呼叫端：True → clahe_denoise，False → clahe。"""
    if mode is not None:
        if mode not in MODES:
            raise ValueError(f"未知的前處理模式：{mode!r}（可用：{', '.join(MODES)}）")
        return mode
    if denoise is not None:
        return "clahe_denoise" if denoise else "clahe"
    if PREPROCESS_PARAMS.get("denoise"):
        return "clahe_denoise"
    return PREPROCESS_PARAMS.get("mode", "clahe")


def apply_mode(image, mode: str):
    """對 BGR 或灰階影像套用指定模式，回傳處理後的影像。"""
    if mode == "raw":
        return image
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if image.ndim == 3 else image
    if mode == "gray":
        return gray
    if mode == "otsu":
        _, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        return binary
    tile = PREPROCESS_PARAMS["clahe_tile_grid_size"]
    clahe = cv2.createCLAHE(clipLimit=PREPROCESS_PARAMS["clahe_clip_limit"], tileGridSize=(tile, tile))
    enhanced = clahe.apply(gray)
    if mode == "clahe_denoise":
        enhanced = cv2.fastNlMeansDenoising(enhanced, h=PREPROCESS_PARAMS["denoise_strength"])
    return enhanced


def preprocess(
    frame: Frame,
    roi: Optional[dict] = None,
    denoise: Optional[bool] = None,
    mode: Optional[str] = None,
) -> PreprocessedFrame:
    """
    Args:
        frame: 原始影格。
        roi: 裁切範圍 {"x","y","w","h"}（0~1 相對比例）；None 表示全畫面。
        denoise: 舊參數，見 resolve_mode。
        mode: 前處理模式；None 時依 denoise 參數或設定檔決定。
    """
    image = frame.image
    height, width = image.shape[:2]

    if roi is not None:
        x, y, w, h = _resolve_roi_pixels(roi, width, height)
        image = image[y:y + h, x:x + w]

    scale = PREPROCESS_PARAMS["upscale_factor"]
    if scale != 1.0:
        image = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)

    processed = apply_mode(image, resolve_mode(mode, denoise))
    return PreprocessedFrame(frame_id=frame.frame_id, timestamp_sec=frame.timestamp_sec, roi_image=processed)
