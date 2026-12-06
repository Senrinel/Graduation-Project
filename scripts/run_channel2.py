"""
Channel 2：大型語言模型（Ollama）批次修正、斷詞、釋義，再查字典取例句。

    python scripts/run_channel2.py --video-id 001 \\
        --ocr-results data/output/001/ocr_on/ocr_results.csv
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config.settings import LLM_CONFIG  # noqa: E402
from src.nlp.channels import finish_run, prepare_subtitles, run_channel2, to_export_records  # noqa: E402
from src.nlp.dictionary import DictionaryIndex  # noqa: E402
from src.nlp.llm_client import OllamaClient  # noqa: E402
from src.nlp.stats import RunReportBuilder  # noqa: E402
from src.ocr.results_io import load_ocr_results  # noqa: E402


def make_client(model: str, base_url: str) -> OllamaClient:
    return OllamaClient(
        model=model, base_url=base_url,
        temperature=LLM_CONFIG["temperature"], num_ctx=LLM_CONFIG["num_ctx"],
        timeout_sec=LLM_CONFIG.get("timeout_sec", 180),
    )


def run(video_id: str, ocr_results_path: str, out_dir: str, model: str = "qwen2.5:7b",
        base_url: str = "http://localhost:11434", dict_db: str = None, llm_client=None):
    builder = RunReportBuilder(channel="channel2", video_id=video_id)
    with builder.time_module("load"):
        raw = load_ocr_results(ocr_results_path)
    subtitles = prepare_subtitles(raw, builder)
    print(f"[channel2] OCR {len(raw)} 筆 → 去重後 {len(subtitles)} 句")
    client = llm_client or make_client(model, base_url)
    if hasattr(client, "warmup"):
        with builder.time_module("llm_warmup"):
            client.warmup()
    with DictionaryIndex(dict_db) as dictionary:
        words = run_channel2(subtitles, client, dictionary, builder)
    return finish_run(to_export_records(words, "channel2"), builder, out_dir, "channel2")


def main() -> None:
    parser = argparse.ArgumentParser(description="Channel 2：大型語言模型")
    parser.add_argument("--video-id", required=True)
    parser.add_argument("--ocr-results", required=True)
    parser.add_argument("--out-dir", default=None, help="預設 data/output/<video-id>/channel2/")
    parser.add_argument("--dict-db", default=None)
    parser.add_argument("--model", default=LLM_CONFIG["default_model"])
    parser.add_argument("--base-url", default=LLM_CONFIG["base_url"])
    args = parser.parse_args()
    out_dir = args.out_dir or f"data/output/{args.video_id}/channel2"
    run(args.video_id, args.ocr_results, out_dir, args.model, args.base_url, dict_db=args.dict_db)


if __name__ == "__main__":
    main()
