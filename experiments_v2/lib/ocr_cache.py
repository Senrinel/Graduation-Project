"""
在主序列格點上執行 OCR 並快取。

格點：片段起點 + i / MASTER_FPS（i = 0, 1, 2…）。每張影格的結果（含所有信心分數的偵測、
前處理與 OCR 耗時）存成 results/cache/ocr/<影片>__<模式>.jsonl，一行一張影格。
同一張影格只跑一次；1 FPS 的影格就是格點 i = 0, 6, 12… 的子集，不同實驗可共用。
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Dict, Iterable, List

from lib.common import CACHE, MASTER_FPS, MIN_CONFIDENCE, log


def cache_path(video_id: str, mode: str) -> Path:
    return CACHE / "ocr" / f"{video_id}__{mode}.jsonl"


def load(video_id: str, mode: str) -> Dict[int, dict]:
    p = cache_path(video_id, mode)
    out: Dict[int, dict] = {}
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rec = json.loads(line)
                out[rec["i"]] = rec
    return out


def ensure(video: dict, mode: str, step: int) -> Dict[int, dict]:
    """確保格點 0, step, 2·step… 都已辨識，回傳完整快取。step=6 即 1 FPS，step=1 即 6 FPS。"""
    import cv2
    import torch

    from src.frame_sampler.sampler import sample_frames
    from src.ocr.recognizer import get_reader
    from src.preprocessing.pipeline import apply_mode

    cached = load(video["id"], mode)
    n_grid = int(round((video["end"] - video["start"]) * MASTER_FPS))
    wanted = list(range(0, n_grid, step))
    missing = [i for i in wanted if i not in cached]
    if not missing:
        return cached

    # 缺的格點都是 g 的倍數時，以 MASTER_FPS / g 取樣即可，不必解碼全部格點
    from math import gcd
    g = 0
    for i in missing:
        g = gcd(g, i)
    g = g or step
    rate = MASTER_FPS / g
    missing_set = set(missing)

    reader = get_reader()
    cap = cv2.VideoCapture(video["path"])
    fps = cap.get(cv2.CAP_PROP_FPS)
    p = cache_path(video["id"], mode)
    p.parent.mkdir(parents=True, exist_ok=True)
    log(f"OCR {video['id']} {mode}：{len(missing)} 張（{rate:g} fps 取樣）")
    done = 0
    t0 = time.perf_counter()
    with open(p, "a", encoding="utf-8") as f:
        for k, frame in enumerate(sample_frames(cap, fps, sample_rate=rate,
                                                start_sec=video["start"], end_sec=video["end"])):
            i = k * g
            if i not in missing_set:
                continue
            ta = time.perf_counter()
            image = apply_mode(frame.image, mode)
            tb = time.perf_counter()
            raw = reader.readtext(image)
            if torch.cuda.is_available():
                torch.cuda.synchronize()
            tc = time.perf_counter()
            rec = {
                "i": i,
                "t": round(i / MASTER_FPS, 4),
                "t_actual": round(frame.timestamp_sec - video["start"], 4),
                "pre_ms": round((tb - ta) * 1000, 2),
                "ocr_ms": round((tc - tb) * 1000, 2),
                "dets": [{"text": text, "conf": round(float(conf), 4),
                          "box": [[round(float(x), 1), round(float(y), 1)] for x, y in box]}
                         for box, text, conf in raw],
            }
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            cached[i] = rec
            done += 1
            if done % 100 == 0:
                rate_s = (time.perf_counter() - t0) / done
                log(f"  {video['id']} {mode} {done}/{len(missing)}（{rate_s:.2f} s/張）")
    cap.release()
    still = [i for i in wanted if i not in cached]
    if still:
        log(f"  [警告] {video['id']} {mode} 有 {len(still)} 個格點無法解碼（片尾或讀取失敗）")
    return cached


def detections(rec: dict, min_conf: float = MIN_CONFIDENCE) -> List[dict]:
    """依閱讀順序（由上而下、由左而右）排列、信心分數達門檻的偵測。"""
    dets = [d for d in rec["dets"] if d["conf"] >= min_conf]

    def key(d):
        ys = [p[1] for p in d["box"]]
        xs = [p[0] for p in d["box"]]
        return (round(min(ys) / 20), min(xs))

    return sorted(dets, key=key)


def frame_text(rec: dict, min_conf: float = MIN_CONFIDENCE) -> str:
    return " ".join(d["text"] for d in detections(rec, min_conf))


def subset(cached: Dict[int, dict], step: int, phase: int = 0) -> List[dict]:
    return [cached[i] for i in sorted(cached) if i % step == phase]


def iter_records(cached: Dict[int, dict], indices: Iterable[int]) -> List[dict]:
    return [cached[i] for i in indices if i in cached]
