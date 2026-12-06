"""src/frame_sampler/sampler.py：依時間取樣，取最接近目標時間的影格。"""

import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.frame_sampler.sampler import sample_frames  # noqa: E402


class FakeCapture:
    """模擬 cv2.VideoCapture：n 張影格，像素值等於影格編號。"""

    def __init__(self, n: int):
        self.n = n
        self.pos = 0

    def grab(self):
        if self.pos >= self.n:
            return False
        self.pos += 1
        return True

    def retrieve(self):
        return True, np.full((2, 2, 3), (self.pos - 1) % 256, dtype=np.uint8)

    def read(self):
        if not self.grab():
            return False, None
        return self.retrieve()

    def set(self, prop, value):
        self.pos = int(value)
        return True

    def get(self, prop):
        return self.pos


@pytest.mark.parametrize("fps,rate,expected", [
    (30.0, 1.0, [0, 30, 60, 90]),
    (30.0, 3.0, [0, 10, 20, 30, 40]),
    (29.97, 1.0, [0, 30, 60, 90]),
])
def test_picks_nearest_frames(fps, rate, expected):
    cap = FakeCapture(int(fps * 4) + 1)
    frames = list(sample_frames(cap, fps, sample_rate=rate))
    picked = [int(f.image[0, 0, 0]) for f in frames]
    assert picked[:len(expected)] == expected
    assert len(set(picked)) == len(picked)


def test_rate_above_source_fps_has_no_duplicates():
    cap = FakeCapture(30)
    frames = list(sample_frames(cap, 10.0, sample_rate=25.0))
    picked = [int(f.image[0, 0, 0]) for f in frames]
    assert len(set(picked)) == len(picked)
