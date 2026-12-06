"""src/nlp/llm_annotator.py：以假 client 驗證批次 JSON 解析與拆半重試。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import json  # noqa: E402
import re  # noqa: E402

from src.nlp.llm_annotator import annotate_batch  # noqa: E402


class BatchClient:
    """依 prompt 內的句子數回應；句數超過 max_ok 時回傳格式錯誤，模擬長批次失敗。"""

    def __init__(self, max_ok: int, fail_text: str = ""):
        self.max_ok = max_ok
        self.fail_text = fail_text
        self.calls = 0

    def generate(self, prompt: str, **kwargs) -> str:
        self.calls += 1
        lines = re.findall(r"^(\d+): (.*)$", prompt, flags=re.M)
        if len(lines) > self.max_ok or any(t == self.fail_text for _, t in lines):
            return "not json"
        items = [{"id": int(i), "corrected_sentence": t,
                  "words": [{"word": t, "lemma": t, "pos": "명사", "translation": "x"}]} for i, t in lines]
        return json.dumps({"items": items}, ensure_ascii=False)


def test_batch_success_in_one_call():
    client = BatchClient(max_ok=8)
    stats = {}
    out = annotate_batch(client, ["가", "나", "다"], stats)
    assert [r.corrected_sentence for r in out] == ["가", "나", "다"]
    assert stats == {"calls": 1, "failed": 0}


def test_batch_halves_until_it_fits():
    client = BatchClient(max_ok=2)
    stats = {}
    out = annotate_batch(client, ["가", "나", "다", "라"], stats)
    assert all(r is not None for r in out)
    assert stats["calls"] == 3 and stats["failed"] == 0


def test_batch_marks_only_bad_sentence_as_failed():
    client = BatchClient(max_ok=8, fail_text="나")
    stats = {}
    out = annotate_batch(client, ["가", "나", "다"], stats)
    assert out[0] is not None and out[1] is None and out[2] is not None
    assert stats["failed"] == 1
