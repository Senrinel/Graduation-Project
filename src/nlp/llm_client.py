"""透過本地 Ollama REST API 呼叫大型語言模型。"""

from __future__ import annotations

import time
from typing import Any, Optional, Protocol, Union

import requests


class LLMClient(Protocol):
    def generate(self, prompt: str, **kwargs) -> str:
        ...


class OllamaClient:
    """
    呼叫 Ollama 的 /api/generate。

    format 可傳 "json" 或 JSON Schema（dict）；傳 schema 時 Ollama 會依 schema 限制輸出結構。
    連線逾時或中斷時重試 max_retries 次，其他 HTTP 錯誤直接拋出。
    """

    def __init__(
        self,
        model: str = "qwen2.5:7b",
        base_url: str = "http://localhost:11434",
        timeout_sec: float = 180.0,
        max_retries: int = 2,
        keep_alive: str = "30m",
        temperature: float = 0.0,
        num_ctx: int = 4096,
        default_num_predict: Optional[int] = None,
    ):
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.timeout_sec = timeout_sec
        self.max_retries = max_retries
        self.keep_alive = keep_alive
        self.temperature = temperature
        self.num_ctx = num_ctx
        self.default_num_predict = default_num_predict

    def _post(self, payload: dict, timeout: float) -> dict:
        response = requests.post(f"{self.base_url}/api/generate", json=payload, timeout=timeout)
        response.raise_for_status()
        return response.json()

    def warmup(self, timeout_sec: float = 180.0) -> bool:
        """先載入模型，避免第一個正式請求把載入時間算進去或逾時。"""
        payload = {
            "model": self.model, "prompt": "{}", "stream": False, "format": "json",
            "keep_alive": self.keep_alive,
            "options": {"num_predict": 1, "temperature": self.temperature, "num_ctx": self.num_ctx},
        }
        try:
            self._post(payload, timeout_sec)
            return True
        except Exception:
            return False

    def generate(
        self,
        prompt: str,
        num_predict: Optional[int] = None,
        timeout_sec: Optional[float] = None,
        format: Union[str, dict, None] = "json",
        **kwargs: Any,
    ) -> str:
        options = {"temperature": self.temperature, "num_ctx": self.num_ctx}
        limit = num_predict if num_predict is not None else self.default_num_predict
        if limit is not None:
            options["num_predict"] = limit
        payload = {
            "model": self.model, "prompt": prompt, "stream": False,
            "keep_alive": self.keep_alive, "options": options,
        }
        if format is not None:
            payload["format"] = format

        timeout = timeout_sec or self.timeout_sec
        for attempt in range(self.max_retries + 1):
            try:
                return self._post(payload, timeout).get("response", "")
            except (requests.exceptions.Timeout, requests.exceptions.ConnectionError):
                if attempt == self.max_retries:
                    raise
                time.sleep(1.0 * (attempt + 1))
        return ""


def call_llm(client: LLMClient, prompt: str, **kwargs) -> str:
    """呼叫 client.generate；測試用的簡化 client 只接受 prompt 時，忽略其他參數。"""
    try:
        return client.generate(prompt, **kwargs)
    except TypeError:
        return client.generate(prompt)
