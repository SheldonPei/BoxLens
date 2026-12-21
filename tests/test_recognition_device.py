from types import SimpleNamespace

import pytest

from boxlens import recognition_device


@pytest.fixture
def runtime(monkeypatch):
    device_calls = []

    def device(name):
        device_calls.append(name)
        kind, _, index = name.partition(":")
        return SimpleNamespace(type=kind, index=int(index) if index else None)

    torch = SimpleNamespace(
        __version__="2.15.0+cpu",
        version=SimpleNamespace(cuda=None),
        cuda=SimpleNamespace(is_available=lambda: False),
        device=device,
    )
    monkeypatch.setattr(recognition_device, "_require_torch", lambda: torch)
    return torch, device_calls


def test_explicit_cpu_skips_cuda_probe(runtime):
    torch, device_calls = runtime
    torch.cuda.is_available = lambda: pytest.fail("CPU mode queried CUDA availability")

    device = recognition_device.resolve_recognition_device("cpu")

    assert (device.type, device.index) == ("cpu", None)
    assert device_calls == ["cpu"]


def test_auto_selects_cuda_only_when_available(runtime):
    torch, device_calls = runtime
    assert recognition_device.resolve_recognition_device("auto").type == "cpu"
    torch.version.cuda = "12.8"
    torch.cuda.is_available = lambda: True

    selected = recognition_device.resolve_recognition_device("auto")
    explicit = recognition_device.resolve_recognition_device("cuda:0")

    assert (selected.type, selected.index) == (explicit.type, explicit.index) == ("cuda", 0)
    assert device_calls == ["cpu", "cuda:0", "cuda:0"]


def test_explicit_cuda_rejects_cpu_only_build(runtime):
    _, device_calls = runtime
    with pytest.raises(RuntimeError, match="CPU 版"):
        recognition_device.resolve_recognition_device("cuda:0")
    assert not device_calls


def test_explicit_cuda_reports_no_visible_gpu_with_cuda_build(runtime):
    torch, device_calls = runtime
    torch.version.cuda = "12.8"
    with pytest.raises(RuntimeError, match=r"CUDA 12.8.*NVIDIA GPU"):
        recognition_device.resolve_recognition_device("cuda")
    assert not device_calls
