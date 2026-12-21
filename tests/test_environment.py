from importlib.metadata import PackageNotFoundError
import platform
from threading import Event
from types import SimpleNamespace

import pytest

from boxlens import environment
from boxlens.data import Cancelled


@pytest.fixture
def local_runtime(tmp_path, monkeypatch):
    runtime = SimpleNamespace(
        executable=str(tmp_path / "BoxLens.exe"),
        modules={},
        versions={},
        commands={},
        probes={},
        imports=[],
        launches=[],
    )

    def import_package(name):
        runtime.imports.append(name)
        value = runtime.modules[name]
        if isinstance(value, Exception):
            raise value
        return value

    def locate_ffmpeg():
        if "ffmpeg" not in runtime.commands:
            raise FileNotFoundError("FFmpeg unavailable")
        return runtime.commands["ffmpeg"]

    def run_command(path, *arguments):
        runtime.launches.append((path, arguments))
        return runtime.probes[path]

    def package_version(name):
        if name not in runtime.versions:
            raise PackageNotFoundError(name)
        return runtime.versions[name]

    monkeypatch.setattr(environment, "sys", SimpleNamespace(executable=runtime.executable, frozen=True))
    monkeypatch.setattr(environment, "_available", lambda name: name in runtime.modules or name in runtime.versions)
    monkeypatch.setattr(environment, "import_module", import_package)
    monkeypatch.setattr(environment, "metadata", SimpleNamespace(version=package_version,
                                                                  PackageNotFoundError=PackageNotFoundError))
    monkeypatch.setattr(environment, "_nvidia_executable", lambda: runtime.commands.get("nvidia-smi"))
    monkeypatch.setattr(environment, "ffmpeg_executable", locate_ffmpeg)
    monkeypatch.setattr(environment, "_local_command", run_command)
    return runtime


def rows(**options):
    result = environment.check_environment(**options)
    assert isinstance(result, tuple)
    return {row.name: row for row in result}


def test_reports_active_application_python_and_missing_optional_components(local_runtime):
    report = rows()

    assert report["BoxLens"].status == "info"
    assert local_runtime.executable in report["BoxLens"].detail
    assert "打包程序" in report["BoxLens"].detail
    assert report["Python"].status == "info" and platform.python_version() in report["Python"].detail
    assert report["操作系统"].status == "info"
    for name in ("PyTorch", "CUDA", "TorchVision", "OpenCV", "Ultralytics", "ONNX", "ONNX Runtime", "FFmpeg"):
        assert report[name].status == "missing" and report[name].detail
    assert report["NVIDIA GPU"].status == "info"
    assert not local_runtime.imports and not local_runtime.launches


def test_cpu_build_still_reports_gpu_driver_and_installed_package_versions(local_runtime, tmp_path):
    def cuda_probe():
        pytest.fail("A CPU build tried to initialize CUDA")

    local_runtime.modules.update(
        torch=SimpleNamespace(__version__="2.15.0+cpu", version=SimpleNamespace(cuda=None),
                              cuda=SimpleNamespace(is_available=cuda_probe)),
        cv2=SimpleNamespace(__version__="5.0"),
        onnxruntime=SimpleNamespace(__version__="1.20", get_available_providers=lambda: ["CPUExecutionProvider"]),
    )
    local_runtime.versions.update(ultralytics="8.4.107", onnx="1.20")
    ffmpeg = str(tmp_path / "ffmpeg.exe")
    nvidia = str(tmp_path / "nvidia-smi.exe")
    local_runtime.commands.update({"ffmpeg": ffmpeg, "nvidia-smi": nvidia})
    local_runtime.probes.update({
        ffmpeg: SimpleNamespace(returncode=0, stdout="ffmpeg version test\nconfiguration", stderr=""),
        nvidia: SimpleNamespace(returncode=0, stdout="NVIDIA Test GPU, 617.42\n", stderr=""),
    })
    progress = []

    report = rows(progress=lambda *event: progress.append(event))

    assert report["PyTorch"].status == "ok" and "2.15.0+cpu" in report["PyTorch"].detail
    assert report["CUDA"].status == "warning" and "CPU 版" in report["CUDA"].detail
    assert report["NVIDIA GPU"].status == "ok" and "NVIDIA Test GPU · 驱动 617.42" in report["NVIDIA GPU"].detail
    assert report["OpenCV"].detail == "5.0"
    assert report["Ultralytics"].detail == "8.4.107" and report["ONNX"].detail == "1.20"
    assert "CPUExecutionProvider" in report["ONNX Runtime"].detail
    assert report["FFmpeg"].status == "ok" and report["FFmpeg"].detail == f"ffmpeg version test\n{ffmpeg}"
    assert "ultralytics" not in local_runtime.imports and "onnx" not in local_runtime.imports
    assert (ffmpeg, ("-version",)) in local_runtime.launches
    assert [event[:2] for event in progress] == [(index, len(report)) for index in range(len(report) + 1)]
    assert all(message for _, _, message in progress)


def test_packaged_ultralytics_is_detected_even_without_version_metadata(local_runtime):
    local_runtime.modules["ultralytics"] = object()

    report = rows()

    assert report["Ultralytics"].status == "ok"
    assert "版本元数据不可用" in report["Ultralytics"].detail
    assert "ultralytics" not in local_runtime.imports


@pytest.mark.parametrize(
    ("available", "native_ops", "cuda_nms", "cuda_status", "vision_status"),
    [(True, True, True, "ok", "ok"), (False, True, True, "warning", "ok"),
     (True, False, False, "ok", "error"), (True, True, False, "ok", "warning")],
)
def test_cuda_health_distinguishes_runtime_visibility_from_torchvision_compatibility(
    local_runtime, available, native_ops, cuda_nms, cuda_status, vision_status,
):
    def has_kernel(operator, device):
        assert (operator, device) == ("torchvision::nms", "CUDA")
        return cuda_nms

    local_runtime.modules.update(
        torch=SimpleNamespace(
            __version__="2.11.0+cu128",
            version=SimpleNamespace(cuda="12.8"),
            cuda=SimpleNamespace(is_available=lambda: available, device_count=lambda: 1,
                                 get_device_name=lambda index: f"NVIDIA Test GPU {index}"),
            _C=SimpleNamespace(_dispatch_has_kernel_for_dispatch_key=has_kernel),
        ),
        torchvision=SimpleNamespace(__version__="0.26.0", extension=SimpleNamespace(_has_ops=lambda: native_ops)),
    )

    report = rows()

    assert report["PyTorch"].status == "ok" and "CUDA 12.8" in report["PyTorch"].detail
    assert report["CUDA"].status == cuda_status and "CUDA 12.8" in report["CUDA"].detail
    assert ("cuda:0 · NVIDIA Test GPU 0" in report["CUDA"].detail) is available
    assert report["TorchVision"].status == vision_status and "0.26.0" in report["TorchVision"].detail


def test_a_failed_probe_does_not_hide_other_dependency_results(local_runtime, tmp_path):
    local_runtime.modules.update(torch=OSError("torch DLL unavailable"), cv2=SimpleNamespace(__version__="5.0"))
    ffmpeg = str(tmp_path / "ffmpeg.exe")
    local_runtime.commands["ffmpeg"] = ffmpeg
    local_runtime.probes[ffmpeg] = SimpleNamespace(returncode=1, stdout="", stderr="invalid FFmpeg binary")

    report = rows()

    assert report["PyTorch"].status == "error" and "torch DLL unavailable" in report["PyTorch"].detail
    assert report["OpenCV"].status == "ok"
    assert report["FFmpeg"].status == "error" and "invalid FFmpeg binary" in report["FFmpeg"].detail


def test_cancellation_does_not_continue_to_later_probes(local_runtime):
    stopped = Event()
    progress = []

    def report(index, total, detail):
        progress.append((index, total, detail))
        stopped.set()

    with pytest.raises(Cancelled):
        environment.check_environment(progress=report, cancelled=stopped.is_set)

    assert len(progress) == 1 and progress[0][0] == 0
    assert not local_runtime.imports and not local_runtime.launches
