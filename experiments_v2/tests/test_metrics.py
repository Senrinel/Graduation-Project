import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from lib.metrics import (  # noqa: E402
    Cue, Segment, bootstrap_diff, cue_recall, edit_distance, extra_char_ratio, frame_cer, fuzzy_cer,
    match_segments, normalize, substring_distance, theoretical_recall, vocab_scores,
)
from lib.vtt import best_window, cues_in, parse_vtt, strip_brackets  # noqa: E402


def test_normalize_keeps_hangul_latin_digits_only():
    assert normalize("[잇몸 만개] It's 3시!") == "잇몸만개Its3시"


def test_substring_distance_ignores_surrounding_text():
    assert substring_distance("안녕하세요", "SLLDLAB 안녕하세요 워크맨") == 0
    assert substring_distance("안녕하세요", "xx안녕하세오yy") == 1
    assert substring_distance("abc", "") == 3
    assert edit_distance("kitten", "sitting") == 3


def test_fuzzy_cer():
    assert fuzzy_cer("오늘 날씨가 좋네요", "로고 오늘날씨가좋네요 로고") == 0.0
    assert fuzzy_cer("가나다라", "가나") == pytest.approx(0.5)
    assert fuzzy_cer("", "아무거나") == 0.0


def test_frame_cer_uses_best_active_cue_with_tolerance():
    cues = [Cue(0.0, 2.0, "첫 번째 문장"), Cue(2.1, 4.0, "두 번째 문장")]
    assert frame_cer(cues, 2.05, "두번째문장") == 0.0
    assert frame_cer(cues, 10.0, "아무거나") is None
    assert frame_cer(cues, 1.0, "") == 1.0


def test_extra_char_ratio():
    cues = [Cue(0, 2, "오늘 날씨가 좋네요")]
    extra, total = extra_char_ratio(cues, 1.0, ["오늘 날씨가", "좋네요", "ODG"])
    assert (extra, total) == (3, 11)


def test_cue_recall_and_theory():
    cues = [Cue(0, 1, "가나다"), Cue(1, 1.4, "라마바"), Cue(5, 6, "")]
    frames = [(0.5, "가나다"), (2.0, "라마바")]
    assert cue_recall(cues, frames) == pytest.approx(0.5)
    assert theoretical_recall(cues, 1.0) == pytest.approx((1.0 + 0.4) / 2)


def test_match_segments_multiline_and_noise():
    cues = [Cue(0, 3, "네 점심에도 먹고 저녁에도 먹어요"), Cue(3, 6, "다음에는 김치찌개 드셔보세요")]
    segs = [
        Segment(0, 3, "네 점심에도 먹고"),       # 兩行字幕的第一行
        Segment(0, 3, "저녁에도 먹어요"),        # 第二行
        Segment(3.2, 6, "다음에는 김치찌개 드셔보세요"),
        Segment(0, 6, "SLLDLAB"),               # 浮水印
    ]
    r = match_segments(segs, cues)
    assert r["segments"] == 4
    assert r["precision"] == pytest.approx(0.75)
    assert r["recall"] == 1.0
    assert r["fragmentation"] == pytest.approx(1.5)


def test_match_segments_counts_repeated_output_as_wrong():
    cues = [Cue(0, 3, "오늘 날씨가 좋네요")]
    segs = [Segment(0.0, 0.0, "오늘 날씨가 좋네요"), Segment(1.0, 1.0, "오늘 날씨가 좋네요"),
            Segment(2.0, 2.0, "오늘 날씨가 좋네오")]
    r = match_segments(segs, cues)
    assert r["recall"] == 1.0
    assert r["precision"] == pytest.approx(1 / 3)
    assert r["fragmentation"] == pytest.approx(3.0)


def test_match_segments_requires_time_overlap():
    cues = [Cue(0, 1, "가나다라")]
    assert match_segments([Segment(5, 6, "가나다라")], cues)["recall"] == 0.0


def test_vocab_scores():
    r = vocab_scores(["학교", "가다", "먹다"], ["학교", "가다", "친구", "오늘"])
    assert r["hit"] == 2
    assert r["precision"] == pytest.approx(2 / 3)
    assert r["recall"] == pytest.approx(0.5)


def test_bootstrap_diff_contains_true_mean():
    a = [0.3, 0.4, 0.5, 0.35, 0.45] * 20
    b = [0.25, 0.3, 0.35, 0.25, 0.35] * 20
    mean, lo, hi = bootstrap_diff(a, b)
    assert mean == pytest.approx(0.1)
    assert lo < mean < hi
    assert lo > 0


def test_vtt_parsing(tmp_path):
    p = tmp_path / "a.vtt"
    p.write_text("WEBVTT\n\n00:00:01.000 --> 00:00:02.500\n<c>안녕</c>하세요\n\n"
                 "00:00:03.000 --> 00:00:04.000\n[자막 카드]\n둘째 줄\n", encoding="utf-8")
    cues = parse_vtt(p)
    assert [(c.start, c.end, c.text) for c in cues] == [(1.0, 2.5, "안녕하세요"), (3.0, 4.0, "[자막 카드] 둘째 줄")]
    assert strip_brackets(cues[1].text) == "자막 카드 둘째 줄"
    assert cues_in(cues, 2.0, 10.0)[0].start == 1.0
    assert best_window(cues, 2.0, step=1.0) in (0.0, 1.0, 2.0)
