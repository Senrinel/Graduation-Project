"""
Channel 2：請大型語言模型修正 OCR 錯字、斷詞、還原辭典形，並依句意給出中文釋義。

annotate_batch() 一次送多句字幕，以 JSON Schema 限制輸出格式。某一批失敗（逾時、
格式錯誤、句數不符）時拆成兩半重試，直到單句；單句仍失敗才記為失敗。
"""

from __future__ import annotations

import json
import re
from typing import List, Optional

from pydantic import BaseModel, Field, ValidationError

from src.nlp.llm_client import LLMClient, call_llm


class LLMWordAnnotation(BaseModel):
    word: str
    lemma: str = ""
    pos: str = ""
    translation: str = ""
    example: str = ""


class LLMAnnotationResult(BaseModel):
    corrected_sentence: str = ""
    words: List[LLMWordAnnotation] = Field(default_factory=list)


BATCH_PROMPT_TEMPLATE = """你是韓文教學助手。下面每一行是用 OCR 從影片畫面讀出的一句韓文字幕，可能有多字、漏字或形近字錯誤。

對每一句：
1. 修正成最可能的原句（corrected_sentence）。
2. 列出句中的實詞：名詞、動詞、形容詞、副詞。助詞（은/는/이/가/을/를/에…）、語尾（-요/-다/-었-…）、代名詞不要列。
3. 每個詞給：句中寫法 word、辭典形 lemma（動詞與形容詞一律以「다」結尾）、詞性 pos、依本句意思的繁體中文釋義 translation。

範例：「저는 어제 친구랑 밥을 먹었어요」
→ 어제/어제/명사/昨天、친구/친구/명사/朋友、밥/밥/명사/飯、먹었어요/먹다/동사/吃

字幕（id: 文字）：
{lines}

回傳 JSON，items 依 id 對應每一句，共 {count} 筆。"""

BATCH_SCHEMA = {
    "type": "object",
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "integer"},
                    "corrected_sentence": {"type": "string"},
                    "words": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "word": {"type": "string"},
                                "lemma": {"type": "string"},
                                "pos": {"type": "string", "enum": ["명사", "동사", "형용사", "부사"]},
                                "translation": {"type": "string"},
                            },
                            "required": ["word", "lemma", "pos", "translation"],
                        },
                    },
                },
                "required": ["id", "corrected_sentence", "words"],
            },
        }
    },
    "required": ["items"],
}

_JSON_CODE_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.DOTALL)


def _extract_json_text(raw_response: str) -> str:
    """模型有時仍會用 ```json 包住回應，先取出其中內容。"""
    match = _JSON_CODE_FENCE_RE.search(raw_response)
    return match.group(1) if match else raw_response


def _parse_batch(raw: str, count: int) -> Optional[List[LLMAnnotationResult]]:
    try:
        items = json.loads(_extract_json_text(raw))["items"]
    except (json.JSONDecodeError, KeyError, TypeError):
        return None
    by_id = {}
    for item in items:
        try:
            by_id[int(item["id"])] = LLMAnnotationResult(
                corrected_sentence=item.get("corrected_sentence", ""), words=item.get("words", []))
        except (KeyError, TypeError, ValueError, ValidationError):
            continue
    if set(by_id) != set(range(1, count + 1)):
        return None
    return [by_id[i] for i in range(1, count + 1)]


def annotate_batch(
    client: LLMClient,
    sentences: List[str],
    stats: Optional[dict] = None,
) -> List[Optional[LLMAnnotationResult]]:
    """
    批次標註。回傳與 sentences 等長的列表，失敗的句子為 None。
    stats 若提供，會累加 calls（請求次數）與 failed（最終失敗句數）。
    """
    if stats is not None:
        stats.setdefault("calls", 0)
        stats.setdefault("failed", 0)
    if not sentences:
        return []

    lines = "\n".join(f"{i}: {s}" for i, s in enumerate(sentences, 1))
    prompt = BATCH_PROMPT_TEMPLATE.format(lines=lines, count=len(sentences))
    parsed = None
    try:
        if stats is not None:
            stats["calls"] += 1
        raw = call_llm(client, prompt, format=BATCH_SCHEMA, num_predict=400 * len(sentences))
        parsed = _parse_batch(raw, len(sentences))
    except Exception as e:
        print(f"  [Channel 2] 批次 {len(sentences)} 句呼叫失敗：{e}", flush=True)

    if parsed is not None:
        return parsed
    if len(sentences) == 1:
        if stats is not None:
            stats["failed"] += 1
        return [None]
    mid = len(sentences) // 2
    return annotate_batch(client, sentences[:mid], stats) + annotate_batch(client, sentences[mid:], stats)
