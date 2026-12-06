"""影格採樣：依目標採樣率，取最接近每個取樣時間點的原始影格。"""

from __future__ import annotations

from typing import Iterator, Optional

import cv2

from src.schemas import Frame


def sample_frames(
    cap: cv2.VideoCapture,
    source_fps: float,
    sample_rate: float = 1.0,
    start_sec: float = 0.0,
    end_sec: Optional[float] = None,
) -> Iterator[Frame]:
    """
    取樣時間點為 start_sec + k/sample_rate（k = 0, 1, 2…），每個時間點取最接近的原始影格。

    以時間而非固定影格間隔計算，非整數比例（例如 29.97 fps 取 0.75 FPS）也不會累積誤差；
    不同採樣率只要取樣間隔成整數倍，取到的影格就是同一批影格的子集。

    Args:
        cap: 已開啟的 VideoCapture。
        source_fps: 原始影片 fps。
        sample_rate: 目標採樣率（FPS）。
        start_sec: 起始時間（秒）。
        end_sec: 結束時間（秒，不含）；None 表示到片尾。
    """
    if source_fps <= 0:
        raise ValueError("source_fps 必須為正數")
    if sample_rate <= 0:
        raise ValueError("sample_rate 必須為正數")

    interval = 1.0 / sample_rate
    src_index = 0
    if start_sec > 0:
        src_index = int(round(start_sec * source_fps))
        cap.set(cv2.CAP_PROP_POS_FRAMES, src_index)

    k = 0
    frame_id = 0
    while True:
        target_sec = start_sec + k * interval
        if end_sec is not None and target_sec >= end_sec - 1e-9:
            break
        target_index = int(round(target_sec * source_fps))

        # 跳過不需要的影格（grab 不解碼，速度較快）
        while src_index < target_index:
            if not cap.grab():
                return
            src_index += 1

        ok, image = cap.read()
        if not ok:
            return
        yield Frame(frame_id=frame_id, timestamp_sec=src_index / source_fps, image=image)
        src_index += 1
        frame_id += 1
        k += 1
        # 採樣率高於原始 fps 時，同一影格不重複輸出
        while int(round((start_sec + k * interval) * source_fps)) < src_index:
            k += 1
