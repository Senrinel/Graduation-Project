"""
Channel 3：斷詞後查不到字典的片段，請大型語言模型依整句上下文推測正確的辭典詞彙。

推測結果會再查一次字典；模型無法判斷時回傳 None。同一句同一片段只問一次（快取）。
"""

from __future__ import annotations

import json
import re
from typing import Optional

from pydantic import BaseModel

from src.nlp.llm_client import LLMClient, call_llm

FALLBACK_PROMPT_TEMPLATE = """下面是一句韓文字幕，可能有 OCR 或斷詞錯誤：
"{sentence}"

其中的片段「{fragment}」在韓中字典查不到，可能是斷詞或 OCR 錯誤造成的破碎文字。
請依上下文推測它最可能對應的辭典詞彙：動詞、形容詞寫成以「다」結尾的辭典形（例如 갔어요 → 가다），名詞用原形。
無法合理推測時 guessed_word 回傳空字串，不要亂猜。

只回傳 JSON：{{"guessed_word": "..."}}
"""

FALLBACK_SCHEMA = {
    "type": "object",
    "properties": {"guessed_word": {"type": "string"}},
    "required": ["guessed_word"],
}


class LLMFallbackResult(BaseModel):
    guessed_word: str = ""


_JSON_CODE_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.DOTALL)
_FALLBACK_CACHE: dict[str, Optional[str]] = {}


def _extract_json_text(raw_response: str) -> str:
    match = _JSON_CODE_FENCE_RE.search(raw_response)
    return match.group(1) if match else raw_response


def clear_fallback_cache() -> None:
    _FALLBACK_CACHE.clear()


def guess_word(client: LLMClient, sentence: str, fragment: str) -> Optional[str]:
    """回傳推測的辭典詞彙；無法推測、格式錯誤或呼叫失敗時回傳 None。"""
    cache_key = f"{sentence.strip()}::{fragment.strip()}"
    if cache_key in _FALLBACK_CACHE:
        return _FALLBACK_CACHE[cache_key]

    prompt = FALLBACK_PROMPT_TEMPLATE.format(sentence=sentence, fragment=fragment)
    guessed: Optional[str] = None
    try:
        raw = call_llm(client, prompt, format=FALLBACK_SCHEMA, num_predict=64)
        data = json.loads(_extract_json_text(raw))
        guessed = LLMFallbackResult(**data).guessed_word.strip() or None
    except (json.JSONDecodeError, TypeError, ValueError):
        guessed = None
    except Exception as e:
        print(f"  [Channel 3] 推測失敗（{fragment}）：{e}", flush=True)
        guessed = None
    _FALLBACK_CACHE[cache_key] = guessed
    return guessed
