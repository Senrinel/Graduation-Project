"""
Channel 3：Mecab-ko 斷詞 + 字典；查不到的片段請大型語言模型推測後再查。

    python scripts/run_channel3.py --video-id 001 \\
        --ocr-results data/output/001/ocr_on/ocr_results.csv
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config.settings import LLM_CONFIG  # noqa: E402
from scripts.run_channel2 import make_client  # noqa: E402
from src.nlp.channels import finish_run, prepare_subtitles, run_channel3, to_export_records  # noqa: E402
from src.nlp.dictionary import DictionaryIndex  # noqa: E402
from src.nlp.stats import RunReportBuilder  # noqa: E402
from src.ocr.results_io import load_ocr_results  # noqa: E402

ENGINE = "mecab"


def run(video_id: str, ocr_results_path: str, out_dir: str, dict_db: str = None,
        model: str = "qwen2.5:7b", base_url: str = "http://localhost:11434", llm_client=None):
    builder = RunReportBuilder(channel="channel3", video_id=video_id)
    with builder.time_module("load"):
        raw = load_ocr_results(ocr_results_path)
    subtitles = prepare_subtitles(raw, builder)
    print(f"[channel3] OCR {len(raw)} 筆 → 去重後 {len(subtitles)} 句")
    client = llm_client or make_client(model, base_url)
    if hasattr(client, "warmup"):
        with builder.time_module("llm_warmup"):
            client.warmup()
    with DictionaryIndex(dict_db) as dictionary:
        words = run_channel3(subtitles, client, dictionary, builder, engine=ENGINE)
    return finish_run(to_export_records(words, "channel3", ENGINE), builder, out_dir, "channel3")


def main() -> None:
    parser = argparse.ArgumentParser(description="Channel 3：Mecab-ko + 大型語言模型補查")
    parser.add_argument("--video-id", required=True)
    parser.add_argument("--ocr-results", required=True)
    parser.add_argument("--out-dir", default=None, help="預設 data/output/<video-id>/channel3/")
    parser.add_argument("--dict-db", default=None)
    parser.add_argument("--model", default=LLM_CONFIG["default_model"])
    parser.add_argument("--base-url", default=LLM_CONFIG["base_url"])
    args = parser.parse_args()
    out_dir = args.out_dir or f"data/output/{args.video_id}/channel3"
    run(args.video_id, args.ocr_results, out_dir, dict_db=args.dict_db, model=args.model, base_url=args.base_url)


if __name__ == "__main__":
    main()
