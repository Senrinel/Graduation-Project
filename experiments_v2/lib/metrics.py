"""
評估指標。定義見 畢業專題/實驗計畫/實驗計畫書_v2.md 第 2 節。

- normalize：比對前的文字正規化（NFC，只留韓文、英文字母、數字，去掉空白與符號）
- substring_distance：G 與 OCR 文字中「最相近的連續片段」的編輯距離（Sellers 演算法）
- frame_cer：單張影格的 CER
- cue_recall：影格層級字幕召回率
- match_segments：去重輸出片段與 CC 的對應，算精確率、召回率、F1、碎片率、邊界誤差
- vocab_scores：詞彙集合的召回率、精確率、F1
"""

from __future__ import annotations

import re
import statistics
import unicodedata
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

_KEEP_RE = re.compile(r"[^0-9A-Za-z가-힣]")

TIME_TOLERANCE = 0.5
MATCH_CER = 0.3


def normalize(text: str) -> str:
    return _KEEP_RE.sub("", unicodedata.normalize("NFC", text or ""))


def edit_distance(a: str, b: str) -> int:
    if a == b:
        return 0
    if len(a) < len(b):
        a, b = b, a
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def substring_distance(pattern: str, text: str) -> int:
    """pattern 與 text 任一連續片段的最小編輯距離；片段起點、終點不計成本。"""
    if not pattern:
        return 0
    if not text:
        return len(pattern)
    prev = [0] * (len(text) + 1)          # 第 0 列全為 0：可從 text 任一位置開始
    for i, cp in enumerate(pattern, 1):
        cur = [i]
        for j, ct in enumerate(text, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (cp != ct)))
        prev = cur
    return min(prev)                     # 可在 text 任一位置結束


def fuzzy_cer(gt: str, ocr: str) -> float:
    """以正規化後的文字計算 CER；gt 為空時回傳 0。"""
    g, o = normalize(gt), normalize(ocr)
    if not g:
        return 0.0
    return substring_distance(g, o) / len(g)


@dataclass
class Cue:
    start: float
    end: float
    text: str


def active_cues(cues: Sequence[Cue], t: float, tol: float = TIME_TOLERANCE) -> List[Cue]:
    return [c for c in cues if c.start - tol <= t <= c.end + tol]


def frame_cer(cues: Sequence[Cue], t: float, ocr_text: str) -> Optional[float]:
    """
    t 時刻（容許 ±0.5 秒）生效的 CC 句子中，取與 OCR 最吻合的一句計算 CER。
    沒有任何 CC 生效時回傳 None（不納入 CER 平均）。
    """
    cand = [c for c in active_cues(cues, t) if normalize(c.text)]
    if not cand:
        return None
    return min(fuzzy_cer(c.text, ocr_text) for c in cand)


def extra_char_ratio(cues: Sequence[Cue], t: float, detections: Sequence[str]) -> Tuple[int, int]:
    """
    回傳 (多餘字元數, OCR 總字元數)。一段偵測文字若是任一生效 CC 的模糊子字串
    （距離 ÷ 長度 ≤ 0.3）就算對應到字幕，否則整段算多餘。
    """
    gts = [normalize(c.text) for c in active_cues(cues, t)]
    extra = total = 0
    for d in detections:
        n = normalize(d)
        if not n:
            continue
        total += len(n)
        if not any(g and substring_distance(n, g) / len(n) <= MATCH_CER for g in gts):
            extra += len(n)
    return extra, total


def cue_recall(cues: Sequence[Cue], frames: Iterable[Tuple[float, str]]) -> float:
    """frames 為 (時間, 該影格 OCR 合併文字)。一句 CC 只要有一張影格 CER ≤ 0.3 就算召回。"""
    import bisect

    frames = sorted(frames)
    times = [t for t, _ in frames]
    valid = [c for c in cues if normalize(c.text)]
    if not valid:
        return 0.0
    hit = 0
    for c in valid:
        lo = bisect.bisect_left(times, c.start - TIME_TOLERANCE)
        hi = bisect.bisect_right(times, c.end + TIME_TOLERANCE)
        if any(fuzzy_cer(c.text, frames[i][1]) <= MATCH_CER for i in range(lo, hi)):
            hit += 1
    return hit / len(valid)


def theoretical_recall(cues: Sequence[Cue], fps: float) -> float:
    """隨機起始相位下，停留 d 秒的字幕被至少取到一張的機率 min(1, d·f) 的平均。"""
    valid = [c for c in cues if normalize(c.text)]
    if not valid:
        return 0.0
    return sum(min(1.0, (c.end - c.start) * fps) for c in valid) / len(valid)


@dataclass
class Segment:
    start: float
    end: float
    text: str


def _segment_matches(seg: Segment, cue: Cue) -> bool:
    s, g = normalize(seg.text), normalize(cue.text)
    if len(s) < 2 or not g:
        return False
    overlap = min(seg.end, cue.end + TIME_TOLERANCE) - max(seg.start, cue.start - TIME_TOLERANCE)
    if overlap < 0:
        return False
    # 片段可能只是多行字幕中的一行，所以比的是「片段是否為 CC 的模糊子字串」
    return substring_distance(s, g) / len(s) <= MATCH_CER


def _same_piece(a: str, b: str) -> bool:
    """兩段正規化文字是否為同一段字幕（較短者是較長者的模糊子字串）。"""
    short, long_ = (a, b) if len(a) <= len(b) else (b, a)
    return substring_distance(short, long_) / len(short) <= MATCH_CER


def match_segments(segments: Sequence[Segment], cues: Sequence[Cue]) -> Dict[str, float]:
    """
    每個片段對應到時間重疊、且文字相符、邊界誤差最小的一句 CC。
    同一句 CC 已有相同文字的片段對應時，後來的片段算重複輸出，不算正確
    （多行字幕的不同行是不同文字，各自算正確）。

    precision = 正確片段數 ÷ 片段總數
    recall    = 至少被一個片段對應到的 CC 句數 ÷ CC 句數
    fragmentation = 對應到 CC 的片段數（含重複）÷ 被召回的 CC 句數（1.0 為理想）
    boundary_error = 對應到 CC 的片段，起點與終點誤差的中位數（秒）
    """
    valid_cues = [c for c in cues if normalize(c.text)]
    segs = sorted((s for s in segments if normalize(s.text)), key=lambda s: (s.start, s.end))
    matched_segs = correct = 0
    pieces: Dict[int, List[str]] = {}
    errors: List[float] = []
    for s in segs:
        best = None
        for idx, c in enumerate(valid_cues):
            if _segment_matches(s, c):
                err = abs(s.start - c.start) + abs(s.end - c.end)
                if best is None or err < best[0]:
                    best = (err, idx, c)
        if best is None:
            continue
        matched_segs += 1
        errors.extend([abs(s.start - best[2].start), abs(s.end - best[2].end)])
        text = normalize(s.text)
        seen = pieces.setdefault(best[1], [])
        if not any(_same_piece(text, t) for t in seen):
            correct += 1
            seen.append(text)
    precision = correct / len(segs) if segs else 0.0
    recall = len(pieces) / len(valid_cues) if valid_cues else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {
        "segments": len(segs),
        "precision": precision,
        "recall": recall,
        "f1": f1,
        "fragmentation": matched_segs / len(pieces) if pieces else 0.0,
        "boundary_error": statistics.median(errors) if errors else 0.0,
    }


def vocab_scores(predicted: Iterable[str], reference: Iterable[str]) -> Dict[str, float]:
    pred = {w for w in predicted if w}
    ref = {w for w in reference if w}
    hit = len(pred & ref)
    precision = hit / len(pred) if pred else 0.0
    recall = hit / len(ref) if ref else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {"predicted": len(pred), "reference": len(ref), "hit": hit,
            "precision": precision, "recall": recall, "f1": f1}


def bootstrap_diff(a: Sequence[float], b: Sequence[float], n: int = 2000, seed: int = 0) -> Tuple[float, float, float]:
    """成對樣本 a、b 的平均差 (a−b) 與 95% 信賴區間，以樣本為單位重抽樣。"""
    import random

    if len(a) != len(b) or not a:
        raise ValueError("a、b 必須等長且非空")
    diffs = [x - y for x, y in zip(a, b)]
    rng = random.Random(seed)
    means = []
    for _ in range(n):
        sample = [diffs[rng.randrange(len(diffs))] for _ in diffs]
        means.append(sum(sample) / len(sample))
    means.sort()
    return sum(diffs) / len(diffs), means[int(0.025 * n)], means[int(0.975 * n) - 1]
