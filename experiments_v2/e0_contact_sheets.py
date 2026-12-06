"""
E0：為每支候選影片挑 300 秒區段，從區段內隨機抽 20 句 CC，擷取該句中點的畫面，
與 CC 文字拼成對照圖（data/gt/sheets/<id>.jpg）。人工看圖確認燒錄字幕與 CC 一致後，
才把影片寫進 testset.yaml。

    python experiments_v2/e0_contact_sheets.py
"""

from __future__ import annotations

import json
import random
import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from lib.vtt import best_window, cues_in, has_hangul, parse_vtt  # noqa: E402

VIDEOS = ROOT / "data" / "videos"
OUT = ROOT / "data" / "gt"
FONT = "C:/Windows/Fonts/malgun.ttf"
SEGMENT_SEC = 300.0
SAMPLES = 20
TILE_W, TILE_H, LABEL_H = 480, 270, 54


def find_vtt(video_id: str) -> Path:
    matches = sorted(VIDEOS.glob(f"{video_id}.ko*.vtt"))
    if not matches:
        raise FileNotFoundError(video_id)
    return matches[0]


def grab(cap: cv2.VideoCapture, t: float):
    cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
    ok, frame = cap.read()
    return frame if ok else None


def make_sheet(video_id: str, seed: int = 0, start: float | None = None) -> dict:
    cues = parse_vtt(find_vtt(video_id))
    if start is None:
        start = best_window(cues, SEGMENT_SEC, skip_head=10.0)
    seg = [c for c in cues_in(cues, start, start + SEGMENT_SEC) if has_hangul(c.text)]
    rng = random.Random(seed)
    picks = sorted(rng.sample(seg, min(SAMPLES, len(seg))), key=lambda c: c.start)
    if not picks:
        print(f"{video_id}: 區段內沒有韓文字幕")
        return {"video_id": video_id, "segment_start": start, "segment_end": start + SEGMENT_SEC, "cue_count": 0,
                "cue_duration_p10": 0, "cue_duration_median": 0, "cue_duration_min": 0}

    font = ImageFont.truetype(FONT, 18)
    cols = 4
    rows = (len(picks) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * TILE_W, rows * (TILE_H + LABEL_H)), "white")
    draw = ImageDraw.Draw(sheet)
    cap = cv2.VideoCapture(str(VIDEOS / f"{video_id}.mp4"))
    for i, c in enumerate(picks):
        frame = grab(cap, start + (c.start + c.end) / 2)
        x, y = (i % cols) * TILE_W, (i // cols) * (TILE_H + LABEL_H)
        if frame is not None:
            tile = cv2.cvtColor(cv2.resize(frame, (TILE_W, TILE_H)), cv2.COLOR_BGR2RGB)
            sheet.paste(Image.fromarray(tile), (x, y))
        draw.text((x + 4, y + TILE_H + 2), f"{i + 1:02d} {c.start:.1f}s", fill="red", font=font)
        draw.text((x + 4, y + TILE_H + 24), c.text[:26], fill="black", font=font)
    cap.release()
    OUT.joinpath("sheets").mkdir(parents=True, exist_ok=True)
    sheet.save(OUT / "sheets" / f"{video_id}.jpg", quality=85)

    durations = np.array([c.duration for c in seg])
    return {
        "video_id": video_id, "segment_start": start, "segment_end": start + SEGMENT_SEC,
        "cue_count": len(seg),
        "cue_duration_p10": float(np.percentile(durations, 10)) if len(seg) else 0,
        "cue_duration_median": float(np.median(durations)) if len(seg) else 0,
        "cue_duration_min": float(durations.min()) if len(seg) else 0,
    }


def main() -> None:
    # 參數格式：<video_id> 或 <video_id>@<起點秒數>
    args = sys.argv[1:] or sorted(p.stem for p in VIDEOS.glob("*.mp4"))
    OUT.mkdir(parents=True, exist_ok=True)
    seg_path = OUT / "segments.json"
    known = {s["video_id"]: s for s in json.loads(seg_path.read_text(encoding="utf-8"))} if seg_path.exists() else {}
    summary = []
    for a in args:
        vid, _, st = a.partition("@")
        s = make_sheet(vid, start=float(st) if st else None)
        known[vid] = s
        summary.append(s)
    seg_path.write_text(json.dumps(list(known.values()), ensure_ascii=False, indent=2), encoding="utf-8")
    for s in summary:
        print(f"{s['video_id']:14s} {s['segment_start']:7.1f}s  cues={s['cue_count']:4d}  "
              f"p10={s['cue_duration_p10']:.2f}s  median={s['cue_duration_median']:.2f}s  min={s['cue_duration_min']:.2f}s")


if __name__ == "__main__":
    main()
