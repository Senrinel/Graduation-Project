"""
韓中字典查詢：讀取 scripts/build_dictionary_index.py 建立的 SQLite 索引。

同一寫法的所有同形詞與詞義全部列出，每個詞義一筆 DictionaryCandidate。
查無中文對應時 translation 為空字串；例句依 DICTIONARY_CONFIG["example_type_priority"] 取一句。
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Dict, List, Optional

from config.settings import DICTIONARY_CONFIG
from src.schemas import DictionaryCandidate


class DictionaryIndex:
    """字典查詢器。整段處理流程共用一個實例，用 with 包住，結束時關閉連線。"""

    def __init__(self, db_path: Optional[str] = None):
        self.db_path = Path(db_path or DICTIONARY_CONFIG["index_db_path"])
        if not self.db_path.exists():
            raise FileNotFoundError(
                f"字典索引不存在：{self.db_path}\n"
                "請先執行 python scripts/build_dictionary_index.py 建立索引。"
            )
        self._conn = sqlite3.connect(str(self.db_path))
        self._conn.row_factory = sqlite3.Row
        self._target_language: str = DICTIONARY_CONFIG["target_language"]
        self._example_priority: List[str] = DICTIONARY_CONFIG["example_type_priority"]

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> "DictionaryIndex":
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()

    def lookup(self, written_form: str) -> List[DictionaryCandidate]:
        """依寫法查詢所有詞義候選；查無時回傳空列表。"""
        entry_rows = self._conn.execute(
            """
            SELECT entry_pk, homonym_number, part_of_speech
            FROM entries WHERE written_form = ?
            ORDER BY entry_pk
            """,
            (written_form,),
        ).fetchall()
        if not entry_rows:
            return []

        candidates: List[DictionaryCandidate] = []
        for entry_row in entry_rows:
            sense_rows = self._conn.execute(
                """
                SELECT sense_pk, sense_num, definition
                FROM senses WHERE entry_pk = ?
                ORDER BY sense_pk
                """,
                (entry_row["entry_pk"],),
            ).fetchall()
            for sense_row in sense_rows:
                candidates.append(
                    DictionaryCandidate(
                        written_form=written_form,
                        part_of_speech=entry_row["part_of_speech"] or "",
                        homonym_number=entry_row["homonym_number"] or "",
                        sense_num=sense_row["sense_num"] or "",
                        definition=sense_row["definition"] or "",
                        example=self._pick_example(sense_row["sense_pk"]),
                        translation=self._pick_translation(sense_row["sense_pk"]),
                    )
                )
        return candidates

    def _pick_example(self, sense_pk: int) -> str:
        """依 example_type_priority 挑一句代表性韓文例句；找不到偏好類型則退回第一筆。"""
        rows = self._conn.execute(
            """
            SELECT example_type, example_text
            FROM sense_examples WHERE sense_pk = ?
            ORDER BY turn_order
            """,
            (sense_pk,),
        ).fetchall()
        if not rows:
            return ""

        by_type: Dict[Optional[str], str] = {}
        for row in rows:
            by_type.setdefault(row["example_type"], row["example_text"])

        for preferred_type in self._example_priority:
            if preferred_type in by_type:
                return by_type[preferred_type]
        return rows[0]["example_text"]

    def _pick_translation(self, sense_pk: int) -> str:
        """取該詞義在目標語言（預設中文）的翻譯；查無對應則回傳空字串。"""
        row = self._conn.execute(
            """
            SELECT lemma FROM equivalents
            WHERE sense_pk = ? AND language = ?
            LIMIT 1
            """,
            (sense_pk, self._target_language),
        ).fetchone()
        return row["lemma"] if row else ""
