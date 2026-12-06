"""
Channel 1：本地斷詞器 + 字典。

    python scripts/run_channel1.py --video-id 001 --engine okt \\
        --ocr-results data/output/001/ocr_on/ocr_results.csv
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.nlp.channels import finish_run, prepare_subtitles, run_channel1, to_export_records  # noqa: E402
from src.nlp.dictionary import DictionaryIndex  # noqa: E402
from src.nlp.stats import RunReportBuilder  # noqa: E402
from src.nlp.tokenizer import SUPPORTED_ENGINES  # noqa: E402
from src.ocr.results_io import load_ocr_results  # noqa: E402


def run(video_id: str, engine: str, ocr_results_path: str, out_dir: str, dict_db: str = None):
    if engine not in SUPPORTED_ENGINES:
        raise ValueError(f"不支援的引擎：{engine}（可用：{SUPPORTED_ENGINES}）")
    channel_name = f"channel1_{engine}"
    builder = RunReportBuilder(channel=channel_name, video_id=video_id)
    with builder.time_module("load"):
        raw = load_ocr_results(ocr_results_path)
    subtitles = prepare_subtitles(raw, builder)
    print(f"[{channel_name}] OCR {len(raw)} 筆 → 去重後 {len(subtitles)} 句")
    with DictionaryIndex(dict_db) as dictionary:
        words = run_channel1(subtitles, engine, dictionary, builder)
    return finish_run(to_export_records(words, "channel1", engine), builder, out_dir, channel_name)


def main() -> None:
    parser = argparse.ArgumentParser(description="Channel 1：本地斷詞器 + 字典")
    parser.add_argument("--video-id", required=True)
    parser.add_argument("--engine", required=True, choices=SUPPORTED_ENGINES)
    parser.add_argument("--ocr-results", required=True)
    parser.add_argument("--out-dir", default=None, help="預設 data/output/<video-id>/channel1_<engine>/")
    parser.add_argument("--dict-db", default=None)
    args = parser.parse_args()
    out_dir = args.out_dir or f"data/output/{args.video_id}/channel1_{args.engine}"
    run(args.video_id, args.engine, args.ocr_results, out_dir, dict_db=args.dict_db)


if __name__ == "__main__":
    main()
