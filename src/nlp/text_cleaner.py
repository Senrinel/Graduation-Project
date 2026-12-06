"""OCR 文字清理：只保留韓文字元與空白。"""

from __future__ import annotations

import re

# 韓文音節 AC00-D7A3、字母 1100-11FF、相容字母 3130-318F、擴充字母 A960-A97F 與 D7B0-D7FF
_NON_HANGUL_OR_SPACE_RE = re.compile("[^ᄀ-ᇿ㄰-㆏가-힣ꥠ-꥿ힰ-퟿\\s]")
_WHITESPACE_RE = re.compile(r"\s+")


def clean_ocr_text(raw_text: str) -> str:
    """移除韓文以外的字元（英數字、標點、其他語言），連續空白收成一個。"""
    if not raw_text:
        return ""
    return _WHITESPACE_RE.sub(" ", _NON_HANGUL_OR_SPACE_RE.sub("", raw_text)).strip()
