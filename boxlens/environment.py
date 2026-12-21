"""Inspect the local BoxLens runtime and its optional AI components."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from importlib import import_module, metadata, util
import os
from pathlib import Path
import platform
import shutil
import struct
import subprocess
import sys

from . import __version__
from .data import Cancelled
from .video import ffmpeg_executable


@dataclass(frozen=True)
class EnvironmentCheck:
    name: str
    status: str
    detail: str


def _boxlens():
    launch = "打包程序" if getattr(sys, "frozen", False) else "源码运行"
    return "info", f"{__version__} · {launch}\n{sys.executable}"


def _python():
    bits = struct.calcsize("P") * 8
    return "info", f"{platform.python_implementation()} {platform.python_version()} · {bits} 位"


def _os():
    system = platform.system()
    version = platform.version() if system == "Windows" else platform.release()
    return "info", f"{system} · {version} · {platform.machine()}"


def _available(module):
    return module in sys.modules or util.find_spec(module) is not None


def _optional_module(module):
    return import_module(module) if _available(module) else None


def _package_version(module, distribution):
    if not _available(module):
        return "missing", "当前运行环境未包含此组件。"
    try:
        return "ok", metadata.version(distribution)
    except metadata.PackageNotFoundError:
        return "ok", "已包含组件，版本元数据不可用。"


def _pytorch():
    torch = _optional_module("torch")
    if torch is None:
        return "missing", "当前运行环境未包含 PyTorch。"
    cuda = torch.version.cuda
    build = f"CUDA {cuda}" if cuda else "CPU"
    return "ok", f"{torch.__version__} · {build} 版"


def _cuda():
    torch = _optional_module("torch")
    if torch is None:
        return "missing", "需要 PyTorch 才能检查 CUDA 推理。"
    if not torch.version.cuda:
        return "warning", "当前 PyTorch 为 CPU 版。CUDA 推理需要 CUDA 版 PyTorch 和 TorchVision。"
    version = f"PyTorch CUDA {torch.version.cuda}"
    if not torch.cuda.is_available():
        return "warning", f"{version} · 未检测到可用的 CUDA 设备。"
    gpu = torch.cuda.get_device_name(0)
    count = torch.cuda.device_count()
    return "ok", f"{version} · {count} 个可用设备\ncuda:0 · {gpu}"


def _local_command(path, *args):
    return subprocess.run(
        [path, *args], capture_output=True, encoding="utf-8", errors="replace", timeout=5,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def _nvidia_executable():
    if sys.platform != "win32":
        return shutil.which("nvidia-smi")
    paths = (
        Path(os.environ.get("SystemRoot", "C:/Windows")) / "System32" / "nvidia-smi.exe",
        Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "NVIDIA Corporation" / "NVSMI" / "nvidia-smi.exe",
    )
    return next((str(path) for path in paths if path.is_file()), None)


def _nvidia():
    executable = _nvidia_executable()
    if not executable:
        return "info", "当前环境找不到 nvidia-smi。"
    query = _local_command(executable, "--query-gpu=name,driver_version", "--format=csv,noheader")
    if query.returncode != 0:
        return "warning", query.stderr.strip() or query.stdout.strip() or "无法读取 NVIDIA 显卡和驱动信息。"
    devices = []
    for line in query.stdout.splitlines():
        name, _, driver = line.rpartition(",")
        if name and driver:
            devices.append(f"{name.strip()} · 驱动 {driver.strip()}")
    return ("ok", "\n".join(devices)) if devices else ("info", "nvidia-smi 未报告 NVIDIA 显卡。")


def _torchvision():
    vision = _optional_module("torchvision")
    if vision is None:
        return "missing", "当前运行环境未包含 TorchVision。"
    version = str(vision.__version__)
    native_ops = getattr(getattr(vision, "extension", None), "_has_ops", None)
    if native_ops is not None and not native_ops():
        return "error", f"{version} · 无法加载原生算子，请检查 PyTorch 和 TorchVision 是否匹配。"

    torch = _optional_module("torch")
    has_kernel = getattr(getattr(torch, "_C", None), "_dispatch_has_kernel_for_dispatch_key", None)
    if native_ops is not None and has_kernel is not None and torch.version.cuda:
        if not has_kernel("torchvision::nms", "CUDA"):
            return "warning", f"{version} · 未注册 CUDA NMS，请安装与 PyTorch 匹配的 CUDA 版 TorchVision。"
        return "ok", f"{version} · 已注册 CUDA NMS"
    return "ok", version


def _opencv():
    opencv = _optional_module("cv2")
    if opencv is None:
        return "missing", "视频、摄像头和视频流识别需要 OpenCV。"
    return "ok", str(opencv.__version__)


def _onnxruntime():
    runtime = _optional_module("onnxruntime")
    if runtime is None:
        return "missing", "当前运行环境未包含 ONNX Runtime。"
    providers = ", ".join(runtime.get_available_providers())
    return "ok", f"{runtime.__version__} · {providers}" if providers else str(runtime.__version__)


def _ffmpeg():
    try:
        executable = ffmpeg_executable()
    except FileNotFoundError as error:
        return "missing", str(error)
    version = _local_command(executable, "-version")
    if version.returncode != 0:
        return "error", version.stderr.strip() or f"无法运行 {executable}"
    headline = next(iter(version.stdout.splitlines()), "FFmpeg 已找到")
    return "ok", f"{headline}\n{executable}"


_PROBES = (
    ("BoxLens", _boxlens), ("Python", _python), ("操作系统", _os),
    ("PyTorch", _pytorch), ("CUDA", _cuda), ("NVIDIA GPU", _nvidia), ("TorchVision", _torchvision),
    ("OpenCV", _opencv), ("Ultralytics", lambda: _package_version("ultralytics", "ultralytics")),
    ("ONNX", lambda: _package_version("onnx", "onnx")), ("ONNX Runtime", _onnxruntime), ("FFmpeg", _ffmpeg),
)
ENVIRONMENT_COMPONENTS = tuple(name for name, _ in _PROBES)


def check_environment(
    *, progress: Callable[[int, int, str], None] | None = None,
    cancelled: Callable[[], bool] | None = None,
) -> tuple[EnvironmentCheck, ...]:
    results = []
    for index, (name, probe) in enumerate(_PROBES):
        if cancelled and cancelled():
            raise Cancelled("环境检测已取消。")
        if progress:
            progress(index, len(_PROBES), name)
        try:
            status, detail = probe()
        except Exception as error:
            status, detail = "error", str(error) or type(error).__name__
        results.append(EnvironmentCheck(name, status, detail))
    if cancelled and cancelled():
        raise Cancelled("环境检测已取消。")
    if progress:
        progress(len(_PROBES), len(_PROBES), "环境检测完成。")
    return tuple(results)
