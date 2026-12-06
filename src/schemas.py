"""模組之間傳遞資料的模型。"""

from __future__ import annotations

from typing import List
import numpy as np
from pydantic import BaseModel, ConfigDict, Field


class Frame(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    frame_id: int = Field(..., description="影格序號，從 0 開始遞增")
    timestamp_sec: float = Field(..., description="該影格在原始影片中的時間點（秒）")
    image: np.ndarray = Field(..., description="影格原始像素資料 (BGR, H x W x 3)")


class PreprocessedFrame(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    frame_id: int
    timestamp_sec: float
    roi_image: np.ndarray = Field(..., description="前處理後的影像；未設定 ROI 時為全畫面")


class OCRResult(BaseModel):
    frame_id: int
    timestamp_sec: float
    text: str
    bbox: List[List[float]] = Field(..., description="文字邊界框座標，四點多邊形")
    confidence: float = Field(..., ge=0.0, le=1.0)


class DedupedSubtitle(BaseModel):
    text: str
    start_time: float
    end_time: float
    avg_confidence: float = Field(..., ge=0.0, le=1.0)


class ExportRecord(BaseModel):
    原文: str
    中文: str
    詞性: str
    例句: str = ""
    備註: str = ""


class DictionaryCandidate(BaseModel):
    """字典的一個詞義。同一寫法可有多個同形詞，每個同形詞可有多個詞義，全部列出。"""
    written_form: str
    part_of_speech: str = ""
    homonym_number: str = ""
    sense_num: str = ""
    definition: str = Field("", description="韓文釋義")
    example: str = Field("", description="代表性韓文例句；例句本身沒有中文對照")
    translation: str = Field("", description="中文翻譯；查無對應詞彙則為空字串")
