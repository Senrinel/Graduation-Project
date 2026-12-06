"""偵測可用的運算裝置：有 CUDA GPU 時使用 GPU，否則使用 CPU。"""

from __future__ import annotations

import shutil
import subprocess

try:
    import torch
    _TORCH_AVAILABLE = True
except ImportError:
    torch = None  # type: ignore
    _TORCH_AVAILABLE = False


def get_gpu_info() -> list[dict]:
    """回傳每張可用 GPU 的 index、name、total_memory_gb、capability；沒有則回傳空列表。"""
    if not _TORCH_AVAILABLE or not torch.cuda.is_available():
        return []
    infos = []
    for i in range(torch.cuda.device_count()):
        props = torch.cuda.get_device_properties(i)
        infos.append({
            "index": i,
            "name": props.name,
            "total_memory_gb": round(props.total_memory / (1024 ** 3), 2),
            "capability": f"{props.major}.{props.minor}",
        })
    return infos


def check_nvidia_hardware() -> tuple[bool, str]:
    """用 nvidia-smi 確認系統是否有 NVIDIA 顯示卡（不經過 torch）。"""
    if not shutil.which("nvidia-smi"):
        return False, "找不到 nvidia-smi"
    try:
        proc = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,driver_version", "--format=csv,noheader"],
            capture_output=True, text=True, timeout=5,
        )
    except Exception as e:
        return False, str(e)
    if proc.returncode == 0 and proc.stdout.strip():
        return True, proc.stdout.strip().replace("\r", "").split("\n")[0]
    return False, "nvidia-smi 沒有回報任何 GPU"


def detect_compute_device(verbose: bool = True) -> tuple[bool, str, list[dict]]:
    """
    Returns:
        (use_gpu, "cuda" 或 "cpu", GPU 資訊列表)
    """
    gpu_info = get_gpu_info()
    use_gpu = bool(gpu_info)
    if verbose:
        if use_gpu:
            for info in gpu_info:
                print(f"[裝置] GPU {info['index']}: {info['name']}，"
                      f"{info['total_memory_gb']} GB，CUDA capability {info['capability']}")
        else:
            has_hw, hw_name = check_nvidia_hardware()
            if has_hw:
                print(f"[裝置] 偵測到 {hw_name}，但安裝的 PyTorch 沒有 CUDA 支援，改用 CPU。"
                      "請安裝 CUDA 版 PyTorch，例如：pip install torch torchvision "
                      "--index-url https://download.pytorch.org/whl/cu124")
            else:
                print("[裝置] 沒有可用的 GPU，使用 CPU。")
    return use_gpu, ("cuda" if use_gpu else "cpu"), gpu_info
