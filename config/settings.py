"""全專案共用的可調參數。各模組只從這裡讀取參數，不在程式中寫死數值。"""

import os

# E2：3 FPS 是中級影片召回率達 6 FPS 的 95%、且 OCR 時間不超過片長的最低採樣率
SAMPLING = {
    "rate_fps": 3.0,
}

# 預設處理全畫面。只有已知字幕位置固定的影片，才在 ROI_OVERRIDES 以檔名（不含副檔名）
# 指定裁切範圍，座標為 0~1 的相對比例。
ROI = None
ROI_OVERRIDES: dict = {}

PREPROCESS_PARAMS = {
    # E1：CLAHE 平均 CER 最低；去雜訊耗時 1.77 倍且沒有改善；Otsu 顯著變差
    # mode：raw（不處理）、gray、clahe（灰階＋CLAHE）、clahe_denoise、otsu
    "mode": "clahe",
    "clahe_clip_limit": 2.0,
    "clahe_tile_grid_size": 8,
    # denoise 為舊參數，True 時等同 mode="clahe_denoise"，保留給既有呼叫端
    "denoise": False,
    "denoise_strength": 7,
    "upscale_factor": 1.0,
}

OCR_CONFIG = {
    "languages": ["ko"],
    "min_confidence": 0.4,
}

# E3：雜湊表多群組＋模糊比對（D3）、τ = 1 秒，F1 最高組合中最簡單者
DEDUP_CONFIG = {
    "max_gap_sec": 1.0,
    # 0 表示完全相同字串才合併；大於 0 時以正規化編輯距離相似度判斷
    "fuzzy_threshold": 0.8,
}

ANKI_CONFIG = {
    # model_id、deck_id 固定不變，Anki 才會把重複匯入視為同一副牌
    "model_id": 1607392319,
    "deck_id": 2059400110,
    "deck_name": "OCR Subtitle Vocabulary",
}

DICTIONARY_CONFIG = {
    # 國立國語院《한국어기초사전》LMF XML，建成 SQLite 索引後查詢
    "xml_dir": "韩中字典xml",
    "index_db_path": "data/dictionary_index.sqlite3",
    "target_language": "중국어",
    "no_equivalent_marker": "(无对应词汇)",
    # 一個詞義有多筆例句時，依序取第一個存在的類型：句子 > 詞組 > 對話
    "example_type_priority": ["문장", "구", "대화"],
}

API_CONFIG = {
    "host": os.environ.get("HOST", "127.0.0.1"),
    "port": int(os.environ.get("PORT", "8000")),
    "job_db_path": "data/jobs.sqlite3",
    "upload_dir": "data/uploads",
    "data_output_root": "data/output",
    "allowed_video_extensions": [".mkv", ".mp4", ".mov", ".avi"],
    "valid_channels": [
        "channel1_okt", "channel1_komoran", "channel1_kkma", "channel1_mecab",
        "channel2", "channel3",
    ],
    # E4：Channel 1 Komoran F1 最高；Channel 3 品質相當但耗時 39.5 倍，Channel 2 F1 48.4%
    "default_results_channel": "channel1_komoran",
    "denoise_mode": "off",
    "llm_model": os.environ.get("LLM_MODEL", "qwen2.5:7b"),
    "llm_base_url": os.environ.get("LLM_BASE_URL", "http://localhost:11434"),
    "llm_timeout_sec": float(os.environ.get("LLM_TIMEOUT_SEC", "180.0")),
}

LLM_CONFIG = {
    "default_model": API_CONFIG["llm_model"],
    "base_url": API_CONFIG["llm_base_url"],
    "timeout_sec": API_CONFIG["llm_timeout_sec"],
    "warmup_timeout_sec": 180.0,
    "keep_alive": os.environ.get("LLM_KEEP_ALIVE", "30m"),
    "temperature": 0.0,
    "max_retries": 2,
    "num_ctx": 4096,
    # Channel 2 每次請求送出的字幕句數
    "batch_size": 8,
}
