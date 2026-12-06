"""解析 YouTube 韓文 CC（WebVTT），作為燒錄字幕的正確答案。"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass
from pathlib import Path
from typing import List

_TIME_RE = re.compile(r"(\d+):(\d{2}):(\d{2})\.(\d{3})\s+-->\s+(\d+):(\d{2}):(\d{2})\.(\d{3})")
_TAG_RE = re.compile(r"<[^>]+>")
_HANGUL_RE = re.compile("[가-힣]")


@dataclass
class Cue:
    start: float
    end: float
    text: str

    @property
    def duration(self) -> float:
        return self.end - self.start


def _sec(h, m, s, ms) -> float:
    return int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000


def parse_vtt(path: str | Path) -> List[Cue]:
    cues: List[Cue] = []
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    i = 0
    while i < len(lines):
        m = _TIME_RE.search(lines[i])
        if not m:
            i += 1
            continue
        start, end = _sec(*m.groups()[:4]), _sec(*m.groups()[4:])
        i += 1
        text_lines = []
        while i < len(lines) and lines[i].strip():
            text_lines.append(lines[i].strip())
            i += 1
        text = html.unescape(_TAG_RE.sub("", " ".join(text_lines))).strip()
        if text and end > start:
            cues.append(Cue(start, end, text))
    return cues


def strip_brackets(text: str) -> str:
    """去掉綜藝 CC 用來標示畫面字卡的方括號，保留括號內文字。"""
    return re.sub(r"[\[\]]", "", text).strip()


def has_hangul(text: str) -> bool:
    return bool(_HANGUL_RE.search(text))


def cues_in(cues: List[Cue], start: float, end: float) -> List[Cue]:
    """完全落在 [start, end) 內的字幕，時間改為相對 start。"""
    return [Cue(c.start - start, c.end - start, c.text) for c in cues if c.start >= start and c.end <= end]


def best_window(cues: List[Cue], length: float, step: float = 10.0, skip_head: float = 0.0) -> float:
    """找出含韓文字幕總時長最長的 length 秒區間，回傳起點。"""
    if not cues:
        return 0.0
    last = max(c.end for c in cues)
    best_start, best_cover = skip_head, -1.0
    t = skip_head
    while t + length <= last + step:
        cover = sum(c.duration for c in cues if c.start >= t and c.end <= t + length and has_hangul(c.text))
        if cover > best_cover:
            best_start, best_cover = t, cover
        t += step
    return best_start
