"""
時序去重：把連續影格中重複辨識到的同一句字幕合併成一筆，附起訖時間。

每段文字各自維護一個「進行中群組」（以雜湊表保存），同一畫面同時出現多段文字時，
彼此不會互相打斷。同一段文字與上次出現的時間間隔不超過 max_gap_sec 時延長群組，
超過則結束舊群組、建立新群組。max_gap_sec 用來容許 OCR 偶爾漏讀一兩張影格。

比對方式：
- 完全相同字串（fuzzy_threshold = 0）
- 模糊比對（fuzzy_threshold > 0）：正規化編輯距離相似度不低於門檻即視為同一段文字，
  用來合併 OCR 對同一句字幕產生的些微差異。群組輸出的文字取出現次數最多的版本。

deduplicate_single_register() 是只記錄「目前一句」的逐影格比對法，作為對照組。
"""

from __future__ import annotations

from collections import Counter
from typing import Dict, List, Optional

from config.settings import DEDUP_CONFIG
from src.schemas import DedupedSubtitle, OCRResult


def levenshtein(a: str, b: str) -> int:
    """兩字串的編輯距離（替換、插入、刪除各計 1）。"""
    if a == b:
        return 0
    if len(a) < len(b):
        a, b = b, a
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        current = [i]
        for j, cb in enumerate(b, 1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (ca != cb)))
        previous = current
    return previous[-1]


def similarity(a: str, b: str) -> float:
    """正規化相似度 1 - 編輯距離 / 較長字串長度，範圍 0~1。"""
    longest = max(len(a), len(b))
    if longest == 0:
        return 1.0
    return 1.0 - levenshtein(a, b) / longest


class _Group:
    __slots__ = ("key", "variants", "start_time", "last_time", "confidences")

    def __init__(self, text: str, timestamp_sec: float, confidence: float) -> None:
        self.key = text
        self.variants: Counter = Counter({text: 1})
        self.start_time = timestamp_sec
        self.last_time = timestamp_sec
        self.confidences: List[float] = [confidence]

    def extend(self, text: str, timestamp_sec: float, confidence: float) -> None:
        self.variants[text] += 1
        self.last_time = timestamp_sec
        self.confidences.append(confidence)

    def finalize(self) -> DedupedSubtitle:
        return DedupedSubtitle(
            text=self.variants.most_common(1)[0][0],
            start_time=self.start_time,
            end_time=self.last_time,
            avg_confidence=sum(self.confidences) / len(self.confidences),
        )


def deduplicate(
    results: List[OCRResult],
    max_gap_sec: Optional[float] = None,
    fuzzy_threshold: Optional[float] = None,
) -> List[DedupedSubtitle]:
    """
    Args:
        results: 依 timestamp_sec 遞增排序的 OCR 結果。
        max_gap_sec: 同一段文字兩次出現的最大間隔；None 時使用設定檔。
        fuzzy_threshold: 模糊比對門檻；None 時使用設定檔，0 表示只合併完全相同的字串。

    Returns:
        依 start_time 排序的字幕片段。
    """
    gap = DEDUP_CONFIG["max_gap_sec"] if max_gap_sec is None else max_gap_sec
    threshold = DEDUP_CONFIG.get("fuzzy_threshold", 0.0) if fuzzy_threshold is None else fuzzy_threshold

    open_groups: Dict[str, _Group] = {}
    finalized: List[DedupedSubtitle] = []

    for r in results:
        text = r.text.strip()
        if not text:
            continue
        now = r.timestamp_sec

        # 結束已超過時間窗的群組，雜湊表只保留仍可能被延長的群組
        expired = [key for key, g in open_groups.items() if now - g.last_time > gap]
        for key in expired:
            finalized.append(open_groups.pop(key).finalize())

        group = open_groups.get(text)
        if group is None and threshold > 0:
            best_score = threshold
            for candidate in open_groups.values():
                score = similarity(text, candidate.key)
                if score >= best_score:
                    group, best_score = candidate, score

        if group is not None:
            group.extend(text, now, r.confidence)
        else:
            open_groups[text] = _Group(text, now, r.confidence)

    finalized.extend(g.finalize() for g in open_groups.values())
    finalized.sort(key=lambda s: (s.start_time, s.end_time))
    return finalized


def deduplicate_single_register(results: List[OCRResult], max_gap_sec: Optional[float] = None) -> List[DedupedSubtitle]:
    """
    對照組：只記錄目前這一句，文字改變或間隔超過 max_gap_sec 就結束前一句。
    同一畫面有多段文字時，群組會被輪流打斷，產生大量 0 秒碎片。
    """
    gap = DEDUP_CONFIG["max_gap_sec"] if max_gap_sec is None else max_gap_sec
    finalized: List[DedupedSubtitle] = []
    current: Optional[_Group] = None
    for r in results:
        text = r.text.strip()
        if not text:
            continue
        if current is not None and current.key == text and r.timestamp_sec - current.last_time <= gap:
            current.extend(text, r.timestamp_sec, r.confidence)
            continue
        if current is not None:
            finalized.append(current.finalize())
        current = _Group(text, r.timestamp_sec, r.confidence)
    if current is not None:
        finalized.append(current.finalize())
    return finalized
