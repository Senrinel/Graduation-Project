"""各通道共用的執行報告：模組耗時、詞彙數、字典命中、LLM 呼叫次數，寫成單列 CSV。"""

from __future__ import annotations

import csv
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Dict, Optional

from pydantic import BaseModel, Field


class RunReport(BaseModel):
    channel: str
    video_id: str
    run_timestamp: str
    total_time_sec: float = 0.0
    module_times: Dict[str, float] = Field(default_factory=dict)
    word_count_total: int = 0
    dict_hit_count: int = 0
    dict_hit_rate: float = 0.0
    llm_call_count: int = 0
    llm_fallback_success_count: int = 0
    llm_fallback_fail_count: int = 0
    error_count: int = 0

    def to_flat_dict(self) -> dict:
        flat = self.model_dump(exclude={"module_times"})
        for name, elapsed in self.module_times.items():
            flat[f"module_time_{name}"] = elapsed
        return flat


class RunReportBuilder:
    """同名模組可重複計時，耗時累加。"""

    def __init__(self, channel: str, video_id: str):
        self.channel = channel
        self.video_id = video_id
        self._start = time.perf_counter()
        self._module_times: Dict[str, float] = {}
        self._words = 0
        self._hits = 0
        self._llm_calls = 0
        self._fb_success = 0
        self._fb_fail = 0
        self._errors = 0

    @contextmanager
    def time_module(self, name: str):
        t0 = time.perf_counter()
        try:
            yield
        finally:
            self._module_times[name] = self._module_times.get(name, 0.0) + time.perf_counter() - t0

    def record_word(self, dict_hit: bool) -> None:
        self._words += 1
        self._hits += int(dict_hit)

    def record_llm_call(self, fallback_success: Optional[bool] = None, count: int = 1) -> None:
        """fallback_success 只用於 Channel 3；None 表示一般呼叫。"""
        self._llm_calls += count
        if fallback_success is True:
            self._fb_success += count
        elif fallback_success is False:
            self._fb_fail += count

    def record_error(self) -> None:
        self._errors += 1

    def build(self) -> RunReport:
        return RunReport(
            channel=self.channel,
            video_id=self.video_id,
            run_timestamp=time.strftime("%Y-%m-%dT%H:%M:%S"),
            total_time_sec=time.perf_counter() - self._start,
            module_times=dict(self._module_times),
            word_count_total=self._words,
            dict_hit_count=self._hits,
            dict_hit_rate=self._hits / self._words if self._words else 0.0,
            llm_call_count=self._llm_calls,
            llm_fallback_success_count=self._fb_success,
            llm_fallback_fail_count=self._fb_fail,
            error_count=self._errors,
        )

    @staticmethod
    def write_csv(report: RunReport, output_path: str) -> None:
        path = Path(output_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        flat = report.to_flat_dict()
        with open(path, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=list(flat.keys()))
            writer.writeheader()
            writer.writerow(flat)
