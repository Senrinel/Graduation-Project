"""
把各通道的 export.csv 與 stats/<channel>_report.csv 讀成 API 回傳的 JSON。

export.csv 的時間戳記只寫在「備註」欄（例如「…｜字幕 15.0s-15.0s」，由 src/nlp/channels.py 產生），
這裡用正規表達式解析成 timestamp_start / timestamp_end。
"""

from __future__ import annotations

import csv
import math
import re
from pathlib import Path
from typing import Optional

import pandas as pd

from src.export.csv_exporter import EXPORT_COLUMNS

VALID_CHANNELS = [
    "channel1_okt", "channel1_komoran", "channel1_kkma", "channel1_mecab",
    "channel2", "channel3",
]

# 比對「字幕 15.0s-15.0s」這種格式（見模組說明），三個 channel runner 的
# 備註組字方式雖然前綴不同（引擎=.../通道=...），但這個片段格式一致。
_TIMESTAMP_RE = re.compile(r"字幕\s+([\d.]+)s-([\d.]+)s")


def _extract_timestamp_range(note: str) -> tuple[Optional[float], Optional[float]]:
    """從 `備註` 欄位的自由文字中解析出 (timestamp_start, timestamp_end)，解析不到則回傳 (None, None)。"""
    if not isinstance(note, str):
        return None, None
    match = _TIMESTAMP_RE.search(note)
    if not match:
        return None, None
    return float(match.group(1)), float(match.group(2))


class ChannelResultsNotFound(Exception):
    """指定的 video_id/channel 尚未有 export.csv（可能該階段還沒跑、跑失敗，或該 job 未 include_channel2）。"""


def _clean_records(df: pd.DataFrame) -> list[dict]:
    """把 pandas 讀出的 NaN（空字串欄位）轉成 ""，確保 JSON 序列化不會出現 NaN。"""
    records = df.where(df.notna(), "").to_dict(orient="records")
    # 保險：某些數值型欄位的 NaN 在極少數情況下 .where 後仍可能殘留 float('nan')。
    for row in records:
        for k, v in row.items():
            if isinstance(v, float) and math.isnan(v):
                row[k] = ""
    return records


def _attach_structured_timestamps(records: list[dict]) -> list[dict]:
    """在每筆匯出紀錄上加上從 `備註` 解析出的 timestamp_start/timestamp_end（見模組說明）。"""
    for row in records:
        start, end = _extract_timestamp_range(row.get("備註", ""))
        row["timestamp_start"] = start
        row["timestamp_end"] = end
    return records


def list_available_channels(data_output_root: str | Path, video_id: str) -> list[str]:
    """回傳這支影片目前有哪些通道已產生 export.csv（供 status/錯誤訊息參考）。"""
    root = Path(data_output_root) / video_id
    return [ch for ch in VALID_CHANNELS if (root / ch / "export.csv").exists()]


def export_csv_path(data_output_root: str | Path, video_id: str, channel: str) -> Path:
    """回傳指定通道 export.csv 的路徑，檔案不存在時丟出 `ChannelResultsNotFound`。"""
    if channel not in VALID_CHANNELS:
        raise ValueError(f"不支援的 channel：{channel}（可用：{VALID_CHANNELS}）")
    path = Path(data_output_root) / video_id / channel / "export.csv"
    if not path.exists():
        raise ChannelResultsNotFound(
            f"影片 {video_id} 的 {channel} 尚無結果（{path} 不存在）"
            f"——可能該通道尚未執行、執行失敗，或該工作未包含此通道。"
        )
    return path


def read_channel_results(
    data_output_root: str | Path, video_id: str, channel: str,
) -> dict:
    """
    讀取單一通道的匯出結果與統計報告。

    Returns:
        {
            "video_id": str, "channel": str, "record_count": int,
            "records": [
                {
                    "原文":..., "中文":..., "詞性":..., "例句":..., "備註":...,
                    "timestamp_start": float | None, "timestamp_end": float | None,
                }, ...
            ],
            "stats": dict | None,  # RunReport 攤平後的欄位；沒有統計檔時為 None
        }

    timestamp_start / timestamp_end 解析不到時為 None。完全空白的舊檔案視為 0 筆。
    """
    export_path = export_csv_path(data_output_root, video_id, channel)

    try:
        export_df = pd.read_csv(export_path, encoding="utf-8-sig")
    except pd.errors.EmptyDataError:
        export_df = pd.DataFrame(columns=EXPORT_COLUMNS)
    records = _attach_structured_timestamps(_clean_records(export_df))

    stats: Optional[dict] = None
    stats_path = Path(data_output_root) / video_id / "stats" / f"{channel}_report.csv"
    if stats_path.exists():
        stats_df = pd.read_csv(stats_path, encoding="utf-8")
        if not stats_df.empty:
            stats = _clean_records(stats_df)[0]

    return {
        "video_id": video_id,
        "channel": channel,
        "record_count": len(records),
        "records": records,
        "stats": stats,
    }


def resolve_frame_path(data_output_root: str | Path, video_id: str, timestamp: float) -> Optional[Path]:
    """回傳 frames/manifest.csv 中時間最接近 timestamp 的原始影格路徑（彩色原圖，比前處理後的影像好辨認）。"""
    manifest_path = Path(data_output_root) / video_id / "frames" / "manifest.csv"
    if not manifest_path.exists():
        return None

    best_path: Optional[Path] = None
    best_diff: Optional[float] = None
    with open(manifest_path, encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            diff = abs(float(row["timestamp_sec"]) - timestamp)
            if best_diff is None or diff < best_diff:
                best_diff = diff
                best_path = manifest_path.parent / row["filename"]

    if best_path is not None and not best_path.exists():
        return None
    return best_path


def read_subtitles(data_output_root: str | Path, video_id: str) -> list[dict]:
    """Read actual OCR sentences; exported dictionary examples are not subtitles."""
    import json
    local_path = Path(data_output_root) / video_id / 'local.json'
    if local_path.exists():
        return json.loads(local_path.read_text(encoding='utf-8'))['subtitles']
    youtube_path = Path(data_output_root) / video_id / "youtube.json"
    if youtube_path.exists():
        return json.loads(youtube_path.read_text(encoding="utf-8"))["subtitles"]
    from src.dedup.deduplicator import deduplicate
    from src.nlp.text_cleaner import clean_ocr_text
    from src.ocr.results_io import load_ocr_results

    path = Path(data_output_root) / video_id / "ocr_on" / "ocr_results.csv"
    if not path.exists():
        return []
    cleaned = []
    for result in load_ocr_results(str(path)):
        text = clean_ocr_text(result.text)
        if text:
            cleaned.append(result.model_copy(update={"text": text}))
    return [
        {"text": subtitle.text, "start": subtitle.start_time, "end": subtitle.end_time}
        for subtitle in deduplicate(cleaned)
    ]
