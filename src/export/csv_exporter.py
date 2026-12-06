"""把 ExportRecord 寫成 CSV（UTF-8 BOM，Excel 可直接開啟）。"""

from __future__ import annotations

from pathlib import Path
from typing import List

import pandas as pd

from src.schemas import ExportRecord

# 沒有任何紀錄時仍寫出標題列，讀取端才不會遇到 EmptyDataError
EXPORT_COLUMNS = ["原文", "中文", "詞性", "例句", "備註"]


def export_csv(records: List[ExportRecord], output_path: str | Path) -> Path:
    output_path = Path(output_path)
    df = pd.DataFrame([r.model_dump() for r in records], columns=EXPORT_COLUMNS)
    df.to_csv(output_path, index=False, encoding="utf-8-sig")
    return output_path
