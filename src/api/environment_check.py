"""
網頁「環境檢查」按鈕：GPU/CUDA、Ollama、斷詞引擎（Okt、Komoran、Kkma、Mecab-ko）、字典索引、
Python、Java 與主要套件。每項各自 try/except，一項失敗不影響其他項。

斷詞引擎檢查沿用 scripts/check_konlpy_engines.py，會實際初始化引擎（數秒），只在使用者按下時執行。
"""

from __future__ import annotations

import importlib
import platform
import subprocess
import sys
from pathlib import Path


def _item(name: str, ok: bool, detail: str = "") -> dict:
    return {"name": name, "ok": ok, "detail": detail}


def check_python() -> dict:
    """Python 版本（本身一定「有」，只是回報版本字串供確認是否符合預期）。"""
    return _item("Python", True, f"{platform.python_version()}（{sys.executable}）")


def check_gpu() -> dict:
    """GPU / CUDA 是否可用（OCR 強制要求，見 src/ocr/gpu_check.py）。"""
    try:
        import torch
    except ImportError as e:
        return _item("GPU / CUDA", False, f"torch 未安裝：{e}")

    try:
        if not torch.cuda.is_available():
            from src.ocr.gpu_check import check_nvidia_hardware
            has_hw, hw_name = check_nvidia_hardware()
            if has_hw:
                return _item("GPU / CUDA", False, f"偵測到實體顯卡 ({hw_name})，但 PyTorch 缺少 CUDA 支援（為 CPU 版）。請執行 deploy.ps1 自動修復。")
            return _item("GPU / CUDA", True, "未偵測到獨立顯卡，系統平穩降級為 CPU 相容運算模式")
        names = [torch.cuda.get_device_properties(i).name for i in range(torch.cuda.device_count())]
        return _item("GPU / CUDA", True, f"{len(names)} 張可用：{', '.join(names)}")
    except Exception as e:  # noqa: BLE001
        return _item("GPU / CUDA", False, f"{type(e).__name__}: {e}")


def check_java() -> dict:
    """Java（JDK）是否可用——KoNLPy 的 Okt/Komoran/Kkma 底層透過 JPype 呼叫 JVM 所需。"""
    try:
        proc = subprocess.run(
            ["java", "-version"], capture_output=True, text=True, timeout=10,
        )
        version_line = (proc.stderr or proc.stdout or "").splitlines()[0] if (proc.stderr or proc.stdout) else ""
        return _item("Java (JDK)", proc.returncode == 0, version_line)
    except FileNotFoundError:
        return _item("Java (JDK)", False, "找不到 java 執行檔（未安裝或未加入 PATH）")
    except Exception as e:  # noqa: BLE001
        return _item("Java (JDK)", False, f"{type(e).__name__}: {e}")


def check_konlpy_engines() -> list[dict]:
    """Okt、Komoran、Kkma（KoNLPy）與 Mecab-ko。"""
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))
    from scripts.check_konlpy_engines import check_java_engines, check_mecab

    items = []
    try:
        java_results = check_java_engines()
        for name in ("Okt", "Komoran", "Kkma"):
            r = java_results.get(name, {"available": False, "error": "未執行到（konlpy 匯入失敗）"})
            if r.get("available"):
                items.append(_item(
                    f"KoNLPy / {name}", True,
                    f"初始化 {r['init_s']:.2f}s，斷詞 {r['run_s']*1000:.1f}ms",
                ))
            else:
                items.append(_item(f"KoNLPy / {name}", False, r.get("error", "未安裝或初始化失敗")))
    except Exception as e:  # noqa: BLE001
        for name in ("Okt", "Komoran", "Kkma"):
            items.append(_item(f"KoNLPy / {name}", False, f"{type(e).__name__}: {e}"))

    try:
        mecab_result = check_mecab()
        if mecab_result.get("available"):
            items.append(_item(
                "Mecab-ko", True,
                f"backend={mecab_result.get('backend')}，初始化 {mecab_result['init_s']:.3f}s",
            ))
        else:
            items.append(_item("Mecab-ko", False, mecab_result.get("error", "未安裝")))
    except Exception as e:  # noqa: BLE001
        items.append(_item("Mecab-ko", False, f"{type(e).__name__}: {e}"))

    return items


def check_ollama(base_url: str) -> dict:
    """Ollama 服務是否可連線（Channel 2/3 需要）。"""
    try:
        import requests
        resp = requests.get(f"{base_url}/api/tags", timeout=3)
        if resp.status_code == 200:
            models = [m.get("name") for m in resp.json().get("models", [])]
            return _item("Ollama 服務", True, f"{base_url}，已安裝模型：{models or '(無)'}")
        return _item("Ollama 服務", False, f"{base_url} 回應狀態碼 {resp.status_code}")
    except Exception as e:  # noqa: BLE001
        return _item("Ollama 服務", False, f"無法連線 {base_url}：{type(e).__name__}: {e}")


def check_dictionary_index(dict_db_path: str) -> dict:
    """字典索引檔是否存在且可查詢（見 scripts/build_dictionary_index.py）。"""
    path = Path(dict_db_path)
    if not path.exists():
        return _item("字典索引檔", False, f"{path} 不存在，需先執行 scripts/build_dictionary_index.py")
    try:
        import sqlite3
        with sqlite3.connect(str(path)) as conn:
            count = conn.execute("SELECT COUNT(*) FROM entries").fetchone()[0]
        return _item("字典索引檔", True, f"{path}，共 {count} 筆詞條")
    except Exception as e:  # noqa: BLE001
        return _item("字典索引檔", False, f"{path} 存在但查詢失敗：{type(e).__name__}: {e}")


# 「其他開發所需環境」：本專案關鍵 Python 套件是否皆可正確匯入。
_REQUIRED_PACKAGES = [
    ("torch", "OCR GPU 推論"),
    ("cv2", "影片讀取／前處理（opencv-python）"),
    ("easyocr", "Step 4 OCR"),
    ("requests", "Channel 2/3 呼叫 Ollama REST API"),
    ("fastapi", "後端 API"),
    ("pydantic", "標準化 schema"),
    ("konlpy", "Channel 1 斷詞（Okt/Komoran/Kkma）"),
    ("mecab", "Channel 1/3 斷詞（python-mecab-ko）"),
]


def check_python_packages() -> list[dict]:
    items = []
    for module_name, purpose in _REQUIRED_PACKAGES:
        try:
            mod = importlib.import_module(module_name)
            version = getattr(mod, "__version__", "(無版本資訊)")
            items.append(_item(f"套件：{module_name}", True, f"{purpose}｜版本 {version}"))
        except ImportError as e:
            items.append(_item(f"套件：{module_name}", False, f"{purpose}｜未安裝：{e}"))
        except Exception as e:  # noqa: BLE001
            items.append(_item(f"套件：{module_name}", False, f"{purpose}｜匯入時發生例外：{type(e).__name__}: {e}"))
    return items


def check_environment(dict_db_path: str, ollama_base_url: str) -> list[dict]:
    """彙整全部環境檢查項目，回傳一份扁平清單（每項含 name/ok/detail）供 API 直接回傳為 JSON。"""
    items: list[dict] = []
    items.append(check_python())
    items.append(check_gpu())
    items.append(check_java())
    items.extend(check_konlpy_engines())
    items.append(check_ollama(ollama_base_url))
    items.append(check_dictionary_index(dict_db_path))
    items.extend(check_python_packages())
    return items
