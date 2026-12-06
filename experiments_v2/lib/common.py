"""實驗共用：路徑、測試集、標準答案、結果輸出。"""

from __future__ import annotations

import csv
import json
import os
import platform
import sys
import time
from pathlib import Path
from typing import Dict, List

import yaml

EXP_ROOT = Path(__file__).resolve().parent.parent
PROJECT_ROOT = EXP_ROOT.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
if str(EXP_ROOT) not in sys.path:
    sys.path.insert(0, str(EXP_ROOT))

from lib.metrics import Cue  # noqa: E402
from lib.vtt import cues_in, has_hangul, parse_vtt, strip_brackets  # noqa: E402

VIDEO_DIR = EXP_ROOT / "data" / "videos"
GT_DIR = EXP_ROOT / "data" / "gt"
# EXP_SMOKE=1：每級只取一支、每支 20 秒，結果寫到 results_smoke/，用來檢查腳本能否跑完
SMOKE = os.environ.get("EXP_SMOKE") == "1"
RESULTS = EXP_ROOT / ("results_smoke" if SMOKE else "results")
CACHE = RESULTS / "cache"
DECISIONS = RESULTS / "decisions.json"

# OCR 主序列採樣率。其他採樣率都取它的子集：f = MASTER_FPS / k
MASTER_FPS = 6.0
LEVELS = ("easy", "medium", "hard")
MODES = {"P0": "raw", "P1": "gray", "P2": "clahe", "P3": "clahe_denoise", "P4": "otsu"}
MIN_CONFIDENCE = 0.4


def load_testset() -> dict:
    return yaml.safe_load((EXP_ROOT / "testset.yaml").read_text(encoding="utf-8"))


def videos() -> List[dict]:
    ts = load_testset()
    seg = 20 if SMOKE else ts["segment_sec"]
    out, seen = [], set()
    for v in ts["videos"]:
        if SMOKE and v["level"] in seen:
            continue
        seen.add(v["level"])
        v = dict(v)
        v["end"] = v["start"] + seg
        v["path"] = str(VIDEO_DIR / f"{v['id']}.mp4")
        out.append(v)
    return out


def _vtt_path(video_id: str) -> Path:
    matches = sorted(VIDEO_DIR.glob(f"{video_id}.ko*.vtt"))
    if not matches:
        raise FileNotFoundError(f"找不到 {video_id} 的 CC 字幕檔")
    return matches[0]


def load_cues(video: dict, offset: float | None = None) -> List[Cue]:
    """片段內的 CC（時間相對片段起點），去掉方括號，只留含韓文的句子。offset 為整體時間校正。"""
    if offset is None:
        offset = load_offsets().get(video["id"], 0.0)
    raw = cues_in(parse_vtt(_vtt_path(video["id"])), video["start"], video["end"])
    return [Cue(c.start + offset, c.end + offset, strip_brackets(c.text)) for c in raw if has_hangul(c.text)]


def load_offsets() -> Dict[str, float]:
    p = RESULTS / "offsets.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def save_offsets(offsets: Dict[str, float]) -> None:
    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / "offsets.json").write_text(json.dumps(offsets, indent=2), encoding="utf-8")


def load_decisions() -> dict:
    return json.loads(DECISIONS.read_text(encoding="utf-8")) if DECISIONS.exists() else {}


def save_decision(stage: str, decision: dict) -> None:
    d = load_decisions()
    d[stage] = decision
    DECISIONS.parent.mkdir(parents=True, exist_ok=True)
    DECISIONS.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")


def write_csv(path: Path, rows: List[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        path.write_text("", encoding="utf-8")
        return
    keys: List[str] = []
    for r in rows:
        keys.extend(k for k in r if k not in keys)
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        w.writerows(rows)


def write_env(stage_dir: Path, params: dict) -> None:
    """記錄執行環境與參數，附在每個實驗的結果資料夾。"""
    import cv2
    import torch

    env = {
        "time": time.strftime("%Y-%m-%d %H:%M:%S"),
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "torch": torch.__version__,
        "cuda": torch.version.cuda,
        "gpu": torch.cuda.get_device_name(0) if torch.cuda.is_available() else None,
        "opencv": cv2.__version__,
        "params": params,
    }
    try:
        import easyocr
        env["easyocr"] = easyocr.__version__
    except Exception:
        pass
    stage_dir.mkdir(parents=True, exist_ok=True)
    (stage_dir / "env.json").write_text(json.dumps(env, ensure_ascii=False, indent=2), encoding="utf-8")


def level_mean(rows: List[dict], key: str, level: str | None = None) -> float:
    vals = [r[key] for r in rows if (level is None or r["level"] == level) and r.get(key) is not None]
    return sum(vals) / len(vals) if vals else float("nan")


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


os.environ.setdefault("PYTHONIOENCODING", "utf-8")
