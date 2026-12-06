"""
網頁上傳後的背景工作：Phase 1 → Phase 2 → 運算裝置偵測 → Phase 3 → Channel 1/2/3。

- 結果與每一階段的耗時、錯誤寫入 JobStore，前端輪詢查詢。
- video_id 直接使用 job_id。
- Phase 1–3 任一失敗即停止；各通道彼此獨立，單一通道失敗不影響其他通道。
- config_overrides 在執行期間暫時覆寫 config/settings.py 的全域設定，結束後還原。
  設定物件由整個行程共用，同時跑兩個指定不同覆寫值的工作會互相干擾；本工具為單人本機使用。
- stage_functions 供測試注入假的階段函式。
"""

from __future__ import annotations

import contextlib
import sys
import time
from pathlib import Path
from typing import Callable, List, Optional

from config.settings import SAMPLING
from src.api.job_store import JobStore

_OCR_DIRNAME = "ocr_on"

CHANNEL1_ENGINES = ["okt", "komoran", "kkma", "mecab"]

class JobCancelledError(Exception):
    pass

_CANCEL_REQUESTS: set[str] = set()

def request_job_cancellation(job_id: str) -> None:
    _CANCEL_REQUESTS.add(job_id)

def is_job_cancelled(job_id: str, job_store: Optional[JobStore] = None) -> bool:
    if job_id in _CANCEL_REQUESTS:
        return True
    if job_store:
        try:
            job = job_store.get_job(job_id)
            if job and job.get("status") == "cancelled":
                return True
        except Exception:
            pass
    return False

class JobLogTee:
    """把 stdout 同時寫到原本的終端機與 JobStore 的工作日誌。"""
    def __init__(self, target_stream, job_store: JobStore, job_id: str):
        self.target_stream = target_stream
        self.job_store = job_store
        self.job_id = job_id
        self._buf = ""

    def write(self, s: str) -> int:
        ret = self.target_stream.write(s)
        self.target_stream.flush()
        self._buf += s
        while "\n" in self._buf:
            line, self._buf = self._buf.split("\n", 1)
            line = line.strip("\r")
            if line:
                try:
                    self.job_store.record_log(self.job_id, line)
                except Exception:
                    pass
        return ret

    def flush(self) -> None:
        self.target_stream.flush()
        if self._buf.strip():
            try:
                self.job_store.record_log(self.job_id, self._buf.strip())
            except Exception:
                pass
            self._buf = ""

    def fileno(self):
        return getattr(self.target_stream, "fileno", lambda: 1)()

    def isatty(self):
        return getattr(self.target_stream, "isatty", lambda: False)()


# config_overrides 的鍵 → config/settings.py 的 (字典, 欄位)
_CONFIG_OVERRIDE_TARGETS = {
    "min_confidence": ("OCR_CONFIG", "min_confidence"),
    "dedup_max_gap_sec": ("DEDUP_CONFIG", "max_gap_sec"),
    "clahe_clip_limit": ("PREPROCESS_PARAMS", "clahe_clip_limit"),
    "denoise_strength": ("PREPROCESS_PARAMS", "denoise_strength"),
}


@contextlib.contextmanager
def _temporary_settings_override(overrides: Optional[dict]):
    if not overrides:
        yield
        return

    from config import settings as settings_module

    saved: dict[str, object] = {}
    try:
        for key, value in overrides.items():
            if value is None or key not in _CONFIG_OVERRIDE_TARGETS:
                continue
            dict_name, field_name = _CONFIG_OVERRIDE_TARGETS[key]
            target_dict = getattr(settings_module, dict_name)
            saved[key] = target_dict[field_name]
            target_dict[field_name] = value
        yield
    finally:
        for key, value in saved.items():
            dict_name, field_name = _CONFIG_OVERRIDE_TARGETS[key]
            target_dict = getattr(settings_module, dict_name)
            target_dict[field_name] = value


def _count_manifest_rows(manifest_path: Path) -> int:
    """manifest 的資料列數；某些編碼（例如 AV1）OpenCV 無法解碼，Phase 1 不報錯但取到 0 張。"""
    if not manifest_path.exists():
        return 0
    with open(manifest_path, encoding="utf-8-sig") as f:
        return max(sum(1 for _ in f) - 1, 0)  # 扣掉標題列


def _run_stage(
    job_store: JobStore, job_id: str, stage_name: str, fn: Callable, *args, **kwargs
) -> tuple[bool, str]:
    """執行單一階段，捕捉例外（含 GPU 檢查用的 SystemExit），寫入 JobStore。"""
    job_store.update_job(job_id, current_stage=stage_name)
    t0 = time.time()
    try:
        fn(*args, **kwargs)
        elapsed = round(time.time() - t0, 2)
        job_store.record_stage(job_id, stage_name, ok=True, elapsed_sec=elapsed)
        return True, ""
    except SystemExit as e:
        elapsed = round(time.time() - t0, 2)
        error = f"SystemExit(code={e.code})：通常代表 GPU 檢查未通過"
        job_store.record_stage(job_id, stage_name, ok=False, elapsed_sec=elapsed, error=error)
        return False, error
    except Exception as e:  # noqa: BLE001
        elapsed = round(time.time() - t0, 2)
        error = f"{type(e).__name__}: {e}"
        job_store.record_stage(job_id, stage_name, ok=False, elapsed_sec=elapsed, error=error)
        return False, error


def _default_stage_functions() -> dict:
    """延後匯入，測試時不必載入 torch、easyocr。"""
    from scripts.run_phase1 import run as phase1
    from scripts.run_phase2 import run as phase2
    from scripts.run_phase3 import run as phase3
    from scripts.run_channel1 import run as channel1
    from scripts.run_channel2 import run as channel2
    from scripts.run_channel3 import run as channel3
    from src.ocr.gpu_check import detect_compute_device

    return {
        "phase1": phase1, "phase2": phase2, "phase3": phase3,
        "channel1": channel1, "channel2": channel2, "channel3": channel3,
        "gpu_check": detect_compute_device,
    }


def run_full_pipeline(
    job_id: str,
    video_path: str,
    job_store: JobStore,
    include_channel1: bool = True,
    channel1_engines: Optional[List[str]] = None,
    include_channel2: bool = False,
    include_channel3: bool = False,
    denoise: bool = False,
    sample_rate_fps: float = SAMPLING["rate_fps"],
    max_frames: Optional[int] = None,
    dict_db: Optional[str] = None,
    model: str = "qwen2.5:7b",
    base_url: str = "http://localhost:11434",
    data_output_root: str = "data/output",
    config_overrides: Optional[dict] = None,
    stage_functions: Optional[dict] = None,
) -> None:
    """
    在背景執行完整流程。實際邏輯在 _run_full_pipeline_impl；這裡多包一層，
    讓匯入模組或更新狀態時拋出的例外也會把工作標成 failed，前端不會看到工作永遠停在 queued。
    """
    old_stdout = sys.stdout
    tee = JobLogTee(old_stdout, job_store, job_id)
    sys.stdout = tee
    try:
        _run_full_pipeline_impl(
            job_id=job_id, video_path=video_path, job_store=job_store,
            include_channel1=include_channel1, channel1_engines=channel1_engines,
            include_channel2=include_channel2, include_channel3=include_channel3,
            denoise=denoise, sample_rate_fps=sample_rate_fps,
            max_frames=max_frames, dict_db=dict_db, model=model, base_url=base_url,
            data_output_root=data_output_root, config_overrides=config_overrides,
            stage_functions=stage_functions,
        )
    except JobCancelledError as e:
        error_msg = str(e)
        print(f"[中斷] 任務已依使用者要求停止運算：{error_msg} (job_id={job_id})", flush=True)
        try:
            job_store.update_job(job_id, status="cancelled", current_stage="cancelled", error=error_msg)
        except Exception:
            pass
    except Exception as e:  # noqa: BLE001
        error = f"[未預期例外，非個別階段內的錯誤] {type(e).__name__}: {e}"
        print(f"[錯誤] {error}", flush=True)
        try:
            job_store.update_job(job_id, status="failed", current_stage="pipeline_setup", error=error)
        except Exception:
            pass
    finally:
        tee.flush()
        sys.stdout = old_stdout


def _run_full_pipeline_impl(
    job_id: str,
    video_path: str,
    job_store: JobStore,
    include_channel1: bool,
    channel1_engines: Optional[List[str]],
    include_channel2: bool,
    include_channel3: bool,
    denoise: bool,
    sample_rate_fps: float,
    max_frames: Optional[int],
    dict_db: Optional[str],
    model: str,
    base_url: str,
    data_output_root: str,
    config_overrides: Optional[dict],
    stage_functions: Optional[dict],
) -> None:
    def _check_cancelled():
        if is_job_cancelled(job_id, job_store):
            raise JobCancelledError("使用者手動中斷運算")

    _check_cancelled()

    video_id = job_id
    required_keys = ("phase1", "phase2", "phase3", "channel1", "channel2", "channel3", "gpu_check")
    if stage_functions is None:
        fns = _default_stage_functions()
    elif any(k not in stage_functions for k in required_keys):
        # 測試可只覆寫部分階段
        fns = {**_default_stage_functions(), **stage_functions}
    else:
        fns = dict(stage_functions)

    engines_to_run = [e for e in (channel1_engines or CHANNEL1_ENGINES) if e in CHANNEL1_ENGINES]

    job_store.update_job(job_id, status="running")

    root = Path(data_output_root) / video_id
    frames_dir = root / "frames"
    processed_dir = root / "processed"
    denoise_tag = "denoise_on" if denoise else "denoise_off"
    ocr_dir = root / _OCR_DIRNAME
    ocr_csv = ocr_dir / "ocr_results.csv"

    with _temporary_settings_override(config_overrides):
        _check_cancelled()
        ok, err = _run_stage(
            job_store, job_id, "phase1", fns["phase1"],
            video_path, str(frames_dir), sample_rate_fps, max_frames,
        )
        if not ok:
            job_store.update_job(job_id, status="failed", current_stage="phase1", error=err)
            return

        _check_cancelled()
        frame_count = _count_manifest_rows(frames_dir / "manifest.csv")
        if frame_count == 0:
            msg = ("Phase 1 取到 0 張影格，通常是 OpenCV 無法解碼此影片編碼（例如 AV1）。"
                   "請改用 H.264/H.265 影片。")
            job_store.record_stage(job_id, "phase1_frame_check", ok=False, elapsed_sec=0.0, error=msg)
            job_store.update_job(job_id, status="failed", current_stage="phase1_frame_check", error=msg)
            return

        _check_cancelled()
        ok, err = _run_stage(
            job_store, job_id, "phase2", fns["phase2"],
            str(frames_dir), str(processed_dir), None, ("on" if denoise else "off"),
        )
        if not ok:
            job_store.update_job(job_id, status="failed", current_stage="phase2", error=err)
            return

        _check_cancelled()
        job_store.update_job(job_id, current_stage="gpu_check")
        t0 = time.time()
        try:
            device_fn = fns.get("gpu_check")
            if device_fn is None:
                from src.ocr.gpu_check import detect_compute_device
                device_fn = detect_compute_device
            res = device_fn()
            if isinstance(res, tuple):
                use_gpu, device_type, gpu_info = res
            elif isinstance(res, list):
                gpu_info = res
                use_gpu = bool(gpu_info)
            else:
                use_gpu = bool(res)
                gpu_info = []

            if use_gpu:
                names = ", ".join(g["name"] for g in gpu_info) if gpu_info else "CUDA"
                stage_msg = f"使用 GPU（{names}）"
            else:
                stage_msg = "未偵測到 GPU，改用 CPU"

            gpu_ok = True
            gpu_err = stage_msg
            print(f"[裝置] {stage_msg}", flush=True)
        except Exception as e:  # noqa: BLE001
            gpu_ok, gpu_err = False, f"{type(e).__name__}: {e}"

        job_store.record_stage(
            job_id, "gpu_check", ok=gpu_ok, elapsed_sec=round(time.time() - t0, 2), error=gpu_err,
        )
        if not gpu_ok:
            job_store.update_job(job_id, status="failed", current_stage="gpu_check", error=gpu_err)
            return

        _check_cancelled()
        ok, err = _run_stage(
            job_store, job_id, "phase3", fns["phase3"],
            str(processed_dir / denoise_tag), str(ocr_dir),
        )
        if not ok:
            job_store.update_job(job_id, status="failed", current_stage="phase3", error=err)
            return

        # 釋放 EasyOCR 佔用的顯示記憶體，留給 Ollama
        try:
            import gc
            import torch
            gc.collect()
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        except Exception:
            pass

        _check_cancelled()
        if include_channel1:
            for engine in engines_to_run:
                _check_cancelled()
                _run_stage(
                    job_store, job_id, f"channel1_{engine}", fns["channel1"],
                    video_id, engine, str(ocr_csv), str(root / f"channel1_{engine}"), dict_db,
                )

        _check_cancelled()
        if include_channel2:
            _check_cancelled()
            _run_stage(
                job_store, job_id, "channel2", fns["channel2"],
                video_id, str(ocr_csv), str(root / "channel2"), model, base_url, dict_db,
            )

        _check_cancelled()
        if include_channel3:
            _check_cancelled()
            _run_stage(
                job_store, job_id, "channel3", fns["channel3"],
                video_id, str(ocr_csv), str(root / "channel3"), dict_db, model, base_url,
            )

    # Phase 1–3 成功即視為完成；個別通道失敗時，其他通道的結果仍可查詢
    _check_cancelled()
    job_store.update_job(job_id, status="done", current_stage="finished")
