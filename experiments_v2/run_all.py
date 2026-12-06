"""
依序執行 E1–E5，無人值守。每個階段是獨立的子行程，輸出寫到 results/logs/<階段>.log，
進度寫到 results/STATUS.md，全部完成後彙整成 results/SUMMARY.md。任何階段失敗就停止並記錄原因。

    .venv/Scripts/python.exe experiments_v2/run_all.py               # 全部
    .venv/Scripts/python.exe experiments_v2/run_all.py --from E3     # 從 E3 開始（沿用前面的決定）
    .venv/Scripts/python.exe experiments_v2/run_all.py --only E4
    .venv/Scripts/python.exe experiments_v2/run_all.py --smoke       # 每級一支、每支 20 秒，檢查腳本
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
STAGES = [
    ("E1", "e1_preprocess.py", True),
    ("E2", "e2_sampling.py", True),
    ("E3", "e3_dedup.py", False),
    ("E4", "e4_tokenizer.py", False),
    ("E5", "e5_end2end.py", True),
]


def results_dir(smoke: bool) -> Path:
    return HERE / ("results_smoke" if smoke else "results")


def status(out: Path, lines: list) -> None:
    out.mkdir(parents=True, exist_ok=True)
    (out / "STATUS.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def ollama_unload() -> None:
    """OCR 階段前讓 Ollama 釋放顯示記憶體。"""
    import requests

    sys.path.insert(0, str(HERE.parent))
    from config.settings import LLM_CONFIG
    try:
        requests.post(f"{LLM_CONFIG['base_url']}/api/generate",
                      json={"model": LLM_CONFIG["default_model"], "keep_alive": 0}, timeout=30)
    except Exception:
        pass


def precheck(stages: list) -> list:
    problems = []
    sys.path.insert(0, str(HERE.parent))
    sys.path.insert(0, str(HERE))
    try:
        import torch
        if not torch.cuda.is_available():
            problems.append("PyTorch 偵測不到 CUDA GPU")
    except ImportError:
        problems.append("無法匯入 torch，請用專案的 .venv 執行")
    from config.settings import DICTIONARY_CONFIG, LLM_CONFIG
    if not (HERE.parent / DICTIONARY_CONFIG["index_db_path"]).exists():
        problems.append("字典索引不存在，先執行 scripts/build_dictionary_index.py")
    from lib.common import videos
    for v in videos():
        if not Path(v["path"]).exists():
            problems.append(f"缺少影片 {v['path']}")
    if "E4" in stages:
        import requests
        try:
            tags = requests.get(f"{LLM_CONFIG['base_url']}/api/tags", timeout=10).json()
            names = [m["name"] for m in tags.get("models", [])]
            if LLM_CONFIG["default_model"] not in names:
                problems.append(f"Ollama 沒有模型 {LLM_CONFIG['default_model']}")
        except Exception as e:
            problems.append(f"Ollama 無法連線（{e}）")
    return problems


def run_stage(name: str, script: str, out: Path, env: dict) -> tuple[bool, float]:
    log_path = out / "logs" / f"{name}.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    with open(log_path, "w", encoding="utf-8") as log:
        proc = subprocess.Popen([sys.executable, str(HERE / script)], cwd=str(HERE.parent), env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                                errors="replace")
        for line in proc.stdout:
            sys.stdout.write(f"[{name}] {line}")
            sys.stdout.flush()
            log.write(line)
            log.flush()
        proc.wait()
    return proc.returncode == 0, time.time() - t0


def read_csv(path: Path) -> list:
    if not path.exists():
        return []
    with open(path, encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def fmt(x, pct=False, nd=3):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return str(x)
    return f"{v * 100:.1f}%" if pct else f"{v:.{nd}f}"


def table(rows: list, cols: list, pct_cols=()) -> list:
    if not rows:
        return ["（無資料）"]
    out = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    for r in rows:
        out.append("| " + " | ".join(fmt(r.get(c), c in pct_cols) if c not in ("mode", "name", "route", "method",
                                                                             "level", "tau", "k")
                                     else str(r.get(c)) for c in cols) + " |")
    return out


def summarize(out: Path, durations: dict) -> None:
    dec = json.loads((out / "decisions.json").read_text(encoding="utf-8")) if (out / "decisions.json").exists() else {}
    L = ["# 實驗結果摘要", "", f"產生時間：{time.strftime('%Y-%m-%d %H:%M')}", ""]
    L += ["## 各階段耗時", ""] + [f"- {k}：{v / 60:.1f} 分鐘" for k, v in durations.items()] + [""]
    L += ["## 決定", ""]
    for k, v in dec.items():
        brief = {kk: vv for kk, vv in v.items() if kk not in ("offsets", "routes")}
        L.append(f"- **{k}**：{json.dumps(brief, ensure_ascii=False)}")
    L += ["", "## E1 前處理", ""]
    L += table(read_csv(out / "E1" / "summary.csv"),
               ["mode", "name", "cer", "cer_easy", "cer_medium", "cer_hard", "extra_ratio", "pre_ms", "ocr_ms"],
               {"cer", "cer_easy", "cer_medium", "cer_hard", "extra_ratio"})
    L += ["", "## E2 採樣率", ""]
    L += table(read_csv(out / "E2" / "summary.csv"),
               ["k", "fps", "recall", "theory", "recall_easy", "recall_medium", "recall_hard", "r_ocr"],
               {"recall", "theory", "recall_easy", "recall_medium", "recall_hard"})
    L += ["", "## E3 時序去重", ""]
    L += table(read_csv(out / "E3" / "summary.csv"),
               ["method", "tau", "f1", "precision", "recall", "fragmentation", "boundary_error", "segments"],
               {"f1", "precision", "recall"})
    L += ["", "## E4 斷詞與釋義路線", ""]
    L += table(read_csv(out / "E4" / "summary.csv"),
               ["route", "f1", "precision", "recall", "f1_easy", "f1_medium", "f1_hard", "content_dict_hit",
                "time_sec", "llm_failed_sentences"],
               {"f1", "precision", "recall", "f1_easy", "f1_medium", "f1_hard", "content_dict_hit"})
    L += ["", "## E5 端到端", ""]
    L += table([r for r in read_csv(out / "E5" / "summary.csv") if r["level"] != "init_sec"],
               ["level", "cer", "seg_f1", "vocab_f1", "r_ch1", "r_ch2", "r_ch3", "ocr_sec", "total_sec"],
               {"cer", "seg_f1", "vocab_f1"})
    L += ["", "圖表與逐支影片數據在各階段資料夾（E1/…/E5/）。人工檢查表：E4/manual_check_*.csv。"]
    (out / "SUMMARY.md").write_text("\n".join(L) + "\n", encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="start", default="E1")
    ap.add_argument("--only", default=None)
    ap.add_argument("--smoke", action="store_true")
    args = ap.parse_args()

    names = [s[0] for s in STAGES]
    todo = [s for s in STAGES if (args.only and s[0] == args.only) or
            (not args.only and names.index(s[0]) >= names.index(args.start))]
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
    if args.smoke:
        env["EXP_SMOKE"] = "1"
        os.environ["EXP_SMOKE"] = "1"
    out = results_dir(args.smoke)

    problems = precheck([s[0] for s in todo])
    if problems:
        status(out, ["# 狀態：環境檢查失敗", ""] + [f"- {p}" for p in problems])
        print("環境檢查失敗：\n" + "\n".join(problems))
        sys.exit(2)

    lines = ["# 實驗進度", "", f"開始：{time.strftime('%Y-%m-%d %H:%M')}", ""]
    durations = {}
    for name, script, uses_ocr in todo:
        lines.append(f"- {name} 執行中（{time.strftime('%H:%M')} 開始）")
        status(out, lines)
        if uses_ocr:
            ollama_unload()
        ok, sec = run_stage(name, script, out, env)
        durations[name] = sec
        lines[-1] = f"- {name} {'完成' if ok else '失敗'}（{sec / 60:.1f} 分鐘）"
        if not ok:
            lines += ["", f"失敗：見 logs/{name}.log 最後幾行"]
            status(out, lines)
            print(f"\n{name} 失敗，見 {out / 'logs' / (name + '.log')}")
            sys.exit(1)
        status(out, lines)
    lines += ["", f"全部完成：{time.strftime('%Y-%m-%d %H:%M')}"]
    status(out, lines)
    summarize(out, durations)
    print(f"\n完成，摘要：{out / 'SUMMARY.md'}")


if __name__ == "__main__":
    main()
