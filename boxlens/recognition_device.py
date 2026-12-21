"""Select a PyTorch device for model recognition before opening an input."""


def _require_torch():
    try:
        import torch
    except (ImportError, OSError) as error:
        raise RuntimeError("无法加载 PyTorch。请安装 BoxLens 的 AI 依赖后重启程序。") from error
    return torch


def resolve_recognition_device(requested: str):
    if requested not in {"auto", "cpu", "cuda", "cuda:0"}:
        raise ValueError("设备请选择 auto、cpu 或 cuda:0。")
    torch = _require_torch()
    if requested == "cpu":
        return torch.device("cpu")
    if torch.cuda.is_available():
        return torch.device("cuda:0")
    if requested == "auto":
        return torch.device("cpu")
    if torch.version.cuda is None:
        raise RuntimeError(
            f"当前 PyTorch {torch.__version__} 为 CPU 版，不支持 CUDA。请安装 CUDA 版 PyTorch 和 TorchVision。"
        )
    raise RuntimeError(
        f"当前 PyTorch 使用 CUDA {torch.version.cuda}，但未检测到可用的 NVIDIA GPU。请检查显卡驱动和设备状态。"
    )
