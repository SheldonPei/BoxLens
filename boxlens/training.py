"""Run local Ultralytics detection training in an isolated process."""

from __future__ import annotations

import argparse
import csv
from collections.abc import Callable
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from dataclasses import asdict, dataclass, fields
import json
import math
import os
from pathlib import Path, PureWindowsPath
import re
import signal
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory, mkdtemp
import time
import traceback

import yaml

from .data import Cancelled, Dataset, _local_path, _numbered_classes, _read_names


OPTIMIZERS = ("auto", "SGD", "Adam", "AdamW", "RMSProp")
_YAML_SUFFIXES = {".yaml", ".yml"}
_IMAGE_SUFFIXES = {".bmp", ".dng", ".jpeg", ".jpg", ".mpo", ".png", ".tif", ".tiff", ".webp"}
_CANCEL_GRACE = 6.0


@dataclass(frozen=True)
class TrainingOptions:
    data: Path
    weights: Path
    output: Path
    device: str = "auto"
    epochs: int = 100
    imgsz: int = 640
    batch: int = 16
    optimizer: str = "auto"
    lr0: float = .01
    lrf: float = .01
    momentum: float = .937
    weight_decay: float = .0005
    patience: int = 100
    workers: int = 0
    seed: int = 0
    hsv_h: float = .015
    hsv_s: float = .7
    hsv_v: float = .4
    degrees: float = 0.
    translate: float = .1
    scale: float = .5
    fliplr: float = .5
    flipud: float = 0.
    mosaic: float = 1.
    mixup: float = 0.
    plots: bool = True
    resume_run: Path | None = None


@dataclass(frozen=True)
class TrainingResult:
    directory: Path
    epochs_completed: int
    best: Path | None
    last: Path | None
    metrics: Path | None


@dataclass(frozen=True)
class TrainingRun:
    directory: Path
    data: Path
    completed: int
    epochs: int
    device: str
    best: Path | None
    last: Path | None
    metrics: Path | None


def _read_training_run(directory: Path) -> TrainingRun:
    data = directory / "dataset.yaml"
    if not data.is_file() or not (directory / "training.log").is_file():
        raise ValueError("请选择 BoxLens 训练输出目录。")
    try:
        args = yaml.safe_load((directory / "args.yaml").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, yaml.YAMLError):
        args = None
    args = args if isinstance(args, dict) else {}
    epochs = args.get("epochs")
    epochs = epochs if type(epochs) is int and epochs > 0 else 0
    paths = (directory / "weights" / "best.pt", directory / "weights" / "last.pt", directory / "results.csv")
    best, last, metrics = (path if path.is_file() else None for path in paths)
    completed = 0
    if metrics:
        try:
            with metrics.open(encoding="utf-8-sig", newline="") as stream:
                completed = max((int(row["epoch"]) for row in csv.DictReader(stream, skipinitialspace=True)
                                 if (row.get("epoch") or "").strip().isdigit()), default=0)
        except (OSError, UnicodeError, csv.Error):
            pass
    return TrainingRun(directory, data, completed, epochs, str(args.get("device") or ""), best, last, metrics)


def list_training_runs(output: Path) -> tuple[TrainingRun, ...]:
    output = _input_path(output, "output")
    runs = []
    for directory in output.glob("train-*"):
        try:
            if directory.is_dir() and not directory.is_symlink():
                runs.append(((directory / "training.log").stat().st_mtime, _read_training_run(directory)))
        except (OSError, ValueError):
            continue
    return tuple(run for _, run in sorted(runs, key=lambda entry: (entry[0], entry[1].directory.name), reverse=True))


def resume_options(run: TrainingRun) -> TrainingOptions:
    if run.last is None or not run.epochs:
        raise ValueError("该训练缺少 last.pt 或原始训练轮次。")
    device = "cpu" if run.device == "cpu" else "gpu" if run.device else "auto"
    return TrainingOptions(run.data, run.last, run.directory.parent, epochs=run.epochs, device=device,
                           resume_run=run.directory)


@contextmanager
def _lock_run(run):
    # The OS releases the lock if BoxLens or Windows exits during training.
    with (run / ".boxlens-training.lock").open("a+b") as handle:
        if os.name == "nt":
            import msvcrt
            handle.seek(0)
            try:
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as error:
                raise ValueError("这次训练正在另一个 BoxLens 实例中运行。") from error
        else:
            import fcntl
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise ValueError("这次训练正在另一个 BoxLens 实例中运行。") from error
        yield


class TrainingCancelled(Cancelled):
    def __init__(self, directory: Path):
        super().__init__("训练已取消。")
        self.directory = directory


class TrainingFailure(RuntimeError):
    def __init__(self, directory: Path, message: str):
        super().__init__(f"{message}\n训练日志：{directory / 'training.log'}")
        self.directory = directory


def find_training_yaml(dataset: Dataset | None) -> Path | None:
    if dataset is None:
        return None
    if dataset.source.suffix.casefold() in _YAML_SUFFIXES and dataset.source.is_file():
        return dataset.source
    for directory in dict.fromkeys((dataset.source, dataset.root)):
        for name in ("data.yaml", "data.yml"):
            candidate = directory / name
            if candidate.is_file():
                return candidate
    return None


def _input_path(value: Path, field: str) -> Path:
    try:
        location = os.fspath(value)
        if PureWindowsPath(location).drive.startswith("\\\\") or re.match(
            r"^[A-Za-z][A-Za-z0-9+.\-]+:", location
        ):
            raise ValueError(f"请选择本地路径：{location}")
        return _local_path(Path.cwd(), location)
    except (OSError, TypeError, ValueError) as error:
        raise ValueError(f"{field} · {error}") from error


def _check_settings(options: TrainingOptions) -> tuple[Path, Path, Path]:
    if options.device not in ("auto", "cpu", "gpu"):
        raise ValueError("device · 请选择自动、CPU 或 NVIDIA GPU。")
    if options.optimizer not in OPTIMIZERS:
        raise ValueError("optimizer · 请选择受支持的优化器。")
    for name, minimum, maximum in (
        ("epochs", 1, 10000), ("imgsz", 32, 4096), ("batch", 1, 4096),
        ("patience", 0, 10000), ("workers", 0, 32), ("seed", 0, 2**31 - 1),
    ):
        value = getattr(options, name)
        if type(value) is not int or not minimum <= value <= maximum:
            raise ValueError(f"{name} · 请输入 {minimum} 到 {maximum} 之间的整数。")
    if options.imgsz % 32:
        raise ValueError("imgsz · 输入尺寸必须为 32 的倍数。")
    for name in ("lr0", "lrf", "momentum", "weight_decay", "hsv_h", "hsv_s", "hsv_v",
                 "degrees", "translate", "scale", "fliplr", "flipud", "mosaic", "mixup"):
        value = getattr(options, name)
        upper = 180 if name == "degrees" else 1
        if type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= upper:
            raise ValueError(f"{name} · 请输入 0 到 {upper} 之间的有限数值。")
        if (name in ("lr0", "lrf") and value == 0) or (name == "momentum" and value == 1):
            raise ValueError(f"{name} · 学习率必须大于 0，动量必须小于 1。")
    if type(options.plots) is not bool:
        raise ValueError("plots · 请选择是否生成训练图表。")
    data = _input_path(options.data, "data")
    weights = _input_path(options.weights, "weights")
    output = _input_path(options.output, "output")
    if data.suffix.casefold() not in _YAML_SUFFIXES or not data.is_file():
        raise ValueError(f"data · 请选择本地数据集 YAML 文件：{data}")
    if weights.suffix.casefold() != ".pt" or not weights.is_file():
        raise ValueError(f"weights · 请选择本地 Ultralytics .pt 权重文件：{weights}")
    if not output.is_dir():
        raise ValueError(f"output · 请选择已存在的输出目录：{output}")
    return data, weights, output


def _split_inputs(root, split, raw, directory, check_cancel):
    paths = raw if isinstance(raw, list) else [raw]
    if not paths:
        raise ValueError(f"{split} · 请选择包含图片的本地目录或清单。")
    values = []
    for index, value in enumerate(paths, 1):
        check_cancel()
        try:
            path = _local_path(root, value)
            if path.is_dir():
                values.append(str(path))
                continue
            if not path.is_file():
                raise ValueError(f"路径不存在：{path}")
            if path.suffix.casefold() in _IMAGE_SUFFIXES:
                images = [str(path)]
            elif path.suffix.casefold() == ".txt":
                images = []
                with path.open(encoding="utf-8-sig") as listing:
                    for entry in listing:
                        check_cancel()
                        entry = entry.strip()
                        if not entry:
                            continue
                        image = _local_path(path.parent, entry)
                        if not image.is_file() and not entry.startswith(("./", "../", ".\\", "..\\")):
                            image = _local_path(root, entry)
                        if not image.is_file() or image.suffix.casefold() not in _IMAGE_SUFFIXES:
                            raise ValueError(f"图片清单中的文件不可用：{entry}")
                        images.append(str(image))
                if not images:
                    raise ValueError(f"图片清单为空：{path}")
            else:
                raise ValueError(f"请选择图片目录、图片或 TXT 清单：{path}")
        except (OSError, ValueError) as error:
            raise ValueError(f"{split} · {error}") from error
        listing = directory / f"{split}-{index}.txt"
        listing.write_text("\n".join(images) + "\n", encoding="utf-8")
        values.append(str(listing))
    return values if isinstance(raw, list) else values[0]


def _prepare_data(data, directory, check_cancel):
    try:
        config = yaml.safe_load(data.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, yaml.YAMLError) as error:
        raise ValueError(f"无法读取训练数据配置：{error}") from error
    if not isinstance(config, dict):
        raise ValueError("训练数据配置必须包含 YAML 字段映射。")
    names = config.get("names")
    count = config.get("nc")
    if names is None:
        names = _numbered_classes(count)
    names = _read_names(names)
    if count is not None and (type(count) is not int or count != len(names)):
        raise ValueError("nc · 类别数与 names 不匹配。")
    root = _local_path(data.parent, config.get("path") or ".")
    settings = {"path": str(root)}
    for split, value in (
        ("train", config.get("train")),
        ("val", config.get("val", config.get("validation"))),
        ("test", config.get("test")),
    ):
        if split == "test" and value in (None, "", []):
            continue
        settings[split] = _split_inputs(root, split, value, directory, check_cancel)
    settings["names"] = list(names)
    channels = config.get("channels")
    if channels is not None:
        if type(channels) is not int or channels not in (1, 3):
            raise ValueError("channels · 检测训练支持单通道或三通道图片。")
        settings["channels"] = channels
    path = directory / "dataset.yaml"
    path.write_text(yaml.safe_dump(settings, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return path


def prepare_training(options: TrainingOptions, directory: Path) -> Path:
    """Validate settings and emit a local-only dataset configuration."""
    data, _, _ = _check_settings(options)
    return _prepare_data(data, directory, lambda: None)


def _worker_command(request: Path) -> list[str]:
    if getattr(sys, "frozen", False):
        return [sys.executable, "--training-worker", str(request)]
    return [sys.executable, "-m", "boxlens.training", str(request)]


def _stop_worker(process: subprocess.Popen) -> None:
    if process.poll() is not None:
        return
    if os.name == "nt":
        try:
            tool = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "taskkill.exe"
            subprocess.run([str(tool), "/pid", str(process.pid), "/t", "/f"],
                           capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW, timeout=3)
        except (OSError, subprocess.TimeoutExpired):
            pass
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    if process.poll() is None:
        process.kill()
    process.wait()


def _epoch_message(epoch: int, metrics: dict) -> str:
    values = [f"第 {epoch} 轮完成"]
    for key, label in (("metrics/precision(B)", "Precision"), ("metrics/recall(B)", "Recall"),
                       ("metrics/mAP50(B)", "mAP50"), ("metrics/mAP50-95(B)", "mAP50–95")):
        if key in metrics:
            values.append(f"{label} {metrics[key]:.3f}")
    return "  ·  ".join(values)


def _local_font(name="Arial.ttf"):
    system = os.environ.get("SystemRoot")
    if system:
        fonts = Path(system) / "Fonts"
        choices = ("msyh.ttc", "simsun.ttc") if "unicode" in name.casefold() else ("arial.ttf",)
        return next((fonts / file for file in choices if (fonts / file).is_file()), None)
    return None


def _configure_plot_fonts() -> None:
    path = _local_font("Arial.Unicode.ttf")
    if path is not None:
        from matplotlib import font_manager, rcParams

        font_manager.fontManager.addfont(str(path))
        family = font_manager.FontProperties(fname=path).get_name()
        rcParams["font.sans-serif"] = [family, *rcParams["font.sans-serif"]]


def _existing_asset(file, *_args, **_kwargs):
    path = _input_path(file, "weights")
    if not path.is_file():
        raise FileNotFoundError(f"本地模型文件不存在：{path}")
    return str(path)


def train_detector(
    options: TrainingOptions,
    *,
    progress: Callable[[int, int, str], None] | None = None,
    cancelled: Callable[[], bool] | None = None,
) -> TrainingResult:
    def check_cancel():
        if cancelled is not None and cancelled():
            raise Cancelled("训练已取消。")

    check_cancel()
    data, weights, output = _check_settings(options)
    resume_run = _input_path(options.resume_run, "resume") if options.resume_run else None
    if resume_run:
        previous = _read_training_run(resume_run)
        if (resume_run.parent != output or previous.last != weights or previous.data != data
                or previous.epochs != options.epochs):
            raise ValueError("续训需要原始运行目录、数据配置、轮次和 last.pt。")
    run = resume_run or Path(mkdtemp(prefix="train-", dir=output))
    with TemporaryDirectory(prefix="boxlens-training-") as temporary, _lock_run(run):
        scratch = Path(temporary)
        try:
            normalized_directory = run / "resume-data" if resume_run else run
            normalized_directory.mkdir(exist_ok=True)
            normalized = _prepare_data(data, normalized_directory, check_cancel)
        except Cancelled as error:
            raise TrainingCancelled(run) from error
        except (OSError, ValueError):
            if not any(run.iterdir()):
                run.rmdir()
            raise
        environment = os.environ | {
            "YOLO_OFFLINE": "true",
            "YOLO_AUTOINSTALL": "false",
            "YOLO_CONFIG_DIR": str(scratch / "settings"),
            "MPLCONFIGDIR": str(scratch / "matplotlib"),
            "MPLBACKEND": "Agg",
        }
        for name in ("RANK", "LOCAL_RANK", "WORLD_SIZE"):
            environment.pop(name, None)
        request = scratch / "request.json"
        parameters = asdict(options)
        parameters.update(data=str(normalized), weights=str(weights), output=str(run),
                          resume_run=str(resume_run) if resume_run else None)
        request.write_text(json.dumps(parameters, ensure_ascii=False), encoding="utf-8")
        events = scratch / "events.jsonl"
        stop = scratch / "cancel"
        events.touch()
        startup = (
            {"creationflags": subprocess.CREATE_NO_WINDOW}
            if os.name == "nt" else {"start_new_session": True}
        )
        with events.open("rb") as stream, (run / "training.log").open("ab") as log:
            process = subprocess.Popen(
                _worker_command(request), env=environment, stdin=subprocess.DEVNULL,
                stdout=log, stderr=subprocess.STDOUT, **startup,
            )
            epoch = previous.completed if resume_run else 0
            error_message, partial, cancel_at = None, b"", None
            try:
                if progress:
                    progress(epoch, options.epochs, "正在加载训练组件和本地权重")
                while True:
                    chunk = stream.read()
                    for line in (partial + chunk).split(b"\n")[:-1]:
                        event = json.loads(line.decode("utf-8"))
                        if event["type"] == "epoch":
                            epoch = event["epoch"]
                            if progress and cancel_at is None:
                                progress(epoch, options.epochs, _epoch_message(epoch, event["metrics"]))
                        elif event["type"] == "phase" and progress and cancel_at is None:
                            progress(epoch, options.epochs, event["message"])
                        elif event["type"] == "error":
                            error_message = event["message"]
                    partial = (partial + chunk).rsplit(b"\n", 1)[-1]
                    if process.poll() is not None:
                        if not chunk and stream.tell() == events.stat().st_size:
                            break
                        continue
                    if cancel_at is None and cancelled and cancelled():
                        stop.touch()
                        cancel_at = time.monotonic()
                        if progress:
                            progress(epoch, options.epochs, "正在取消训练…")
                    if cancel_at is not None and time.monotonic() - cancel_at >= _CANCEL_GRACE:
                        _stop_worker(process)
                        break
                    time.sleep(.12)
            finally:
                _stop_worker(process)
        if cancel_at is not None or process.returncode == 130:
            raise TrainingCancelled(run)
        if process.returncode:
            message = error_message or f"训练进程退出，返回代码 {process.returncode}。"
            raise TrainingFailure(run, message)
        best = run / "weights" / "best.pt"
        last = run / "weights" / "last.pt"
        metrics = run / "results.csv"
        if not (best.is_file() or last.is_file()):
            raise TrainingFailure(run, "训练未生成权重文件。")
        return TrainingResult(run, epoch, best if best.is_file() else None,
                              last if last.is_file() else None, metrics if metrics.is_file() else None)


def _train_in_worker(request: Path) -> None:
    options = TrainingOptions(**json.loads(request.read_text(encoding="utf-8")))
    run = Path(options.output)
    stop = request.with_name("cancel")
    events = request.with_name("events.jsonl")

    def emit(kind, **details):
        with events.open("a", encoding="utf-8", newline="\n") as stream:
            stream.write(json.dumps({"type": kind, **details}, ensure_ascii=False) + "\n")

    def check_cancel(*_):
        if stop.exists():
            raise Cancelled("训练已取消。")

    check_cancel()
    try:
        import torch
        from ultralytics import YOLO, settings
        from ultralytics.data import utils as data_utils
        from ultralytics.nn import tasks
        from ultralytics.utils import downloads, plotting
    except (ImportError, OSError) as error:
        raise RuntimeError(f"无法加载训练组件。请安装包含 Torch 和 Ultralytics 的 AI 版本。{error}") from error
    # Some Ultralytics versions download fonts and checkpoint assets even in offline mode.
    data_utils.check_font = plotting.check_font = _local_font
    downloads.attempt_download_asset = tasks.attempt_download_asset = _existing_asset
    if options.plots:
        _configure_plot_fonts()
    settings.update({key: False for key in ("sync", "clearml", "comet", "dvc", "mlflow", "raytune",
                                            "tensorboard", "wandb") if key in settings})
    if options.device == "gpu" and not torch.cuda.is_available():
        raise RuntimeError("当前运行环境无法使用 CUDA。请选择 CPU 或使用支持 CUDA 的 PyTorch 环境。")
    device = "0" if options.device != "cpu" and torch.cuda.is_available() else "cpu"
    emit("phase", message="正在准备数据和 NVIDIA GPU" if device != "cpu" else "正在准备数据和 CPU")
    check_cancel()
    weights = Path(options.weights)
    if not weights.is_file():
        raise FileNotFoundError(f"本地权重已不存在：{weights}")
    model = YOLO(str(weights))
    if model.task != "detect":
        raise ValueError(f"权重任务为 {model.task}，需要 detect 目标检测权重。")
    if options.resume_run:
        checkpoint = model.ckpt or {}
        if checkpoint.get("epoch", -1) < 0 or checkpoint.get("optimizer") is None:
            raise ValueError("该 last.pt 缺少续训所需的状态。可使用已有权重开启新训练。")
        if checkpoint["epoch"] + 1 >= options.epochs:
            raise ValueError("该训练已达到原定轮次。")
    active_epoch = -1

    def training_epoch(trainer):
        nonlocal active_epoch
        check_cancel()
        active_epoch = trainer.epoch

    def completed_epoch(trainer):
        check_cancel()
        if trainer.epoch == active_epoch:
            metrics = {}
            for key, value in (trainer.metrics or {}).items():
                try:
                    number = float(value)
                except (TypeError, ValueError):
                    continue
                if math.isfinite(number):
                    metrics[key] = number
            emit("epoch", epoch=trainer.epoch + 1, metrics=metrics)

    for phase in ("on_pretrain_routine_start", "on_pretrain_routine_end", "on_train_batch_end"):
        model.add_callback(phase, check_cancel)
    model.add_callback("on_train_epoch_start", training_epoch)
    model.add_callback("on_fit_epoch_end", completed_epoch)
    advanced = {item.name: getattr(options, item.name) for item in fields(options)
                if item.name not in ("data", "weights", "output", "device", "resume_run")}
    if options.resume_run:
        detector_trainer = model.task_map["detect"]["trainer"]

        class ResumeTrainer(detector_trainer):
            def check_resume(self, overrides):
                super().check_resume(overrides)
                self.args.data = options.data
                self.args.save_dir = str(run)
                self.args.project = str(run.parent)
                self.args.name = run.name
                self.args.device = device

        model.train(trainer=ResumeTrainer, data=options.data, resume=True, device=device)
        return
    # Older Ultralytics versions download reference weights to test AMP on CUDA.
    model.train(
        data=options.data, device=device, project=str(run.parent), name=run.name, exist_ok=True,
        pretrained=True, resume=False, single_cls=False, cache=False, amp=False, save=True, val=True,
        **advanced,
    )


def export_onnx(weights: Path, destination: Path, *, image_size=640, progress=None, cancelled=None) -> Path:
    weights = _input_path(weights, "weights")
    destination = _input_path(destination, "output")
    if weights.suffix.casefold() != ".pt" or not weights.is_file():
        raise ValueError("请选择现有的本地 .pt 权重。")
    if destination.suffix.casefold() != ".onnx" or not destination.parent.is_dir():
        raise ValueError("请选择有效的 .onnx 输出路径。")
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(f"输出文件已存在：{destination}")
    if type(image_size) is not int or not 32 <= image_size <= 4096 or image_size % 32:
        raise ValueError("ONNX 输入尺寸必须为 32 至 4096 之间的 32 的倍数。")
    if cancelled and cancelled():
        raise Cancelled("ONNX 导出已取消。")
    with TemporaryDirectory(prefix=".boxlens-onnx-", dir=destination.parent) as temporary:
        stage = Path(temporary)
        request = stage / "export.json"
        request.write_text(json.dumps({"export_weights": str(weights), "image_size": image_size}), encoding="utf-8")
        environment = {**os.environ, "YOLO_OFFLINE": "true", "YOLO_AUTOINSTALL": "false",
                       "YOLO_CONFIG_DIR": str(stage / "settings")}
        startup = ({"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {"start_new_session": True})
        if progress:
            progress(0, 0, f"正在导出 {weights.name}")
        with (stage / "export.log").open("wb") as log:
            process = subprocess.Popen(_worker_command(request), env=environment, stdin=subprocess.DEVNULL,
                                       stdout=log, stderr=subprocess.STDOUT, **startup)
            try:
                while process.poll() is None:
                    if cancelled and cancelled():
                        raise Cancelled("ONNX 导出已取消。")
                    time.sleep(.12)
            finally:
                _stop_worker(process)
        exported = stage / "model.onnx"
        if process.returncode or not exported.is_file():
            failure = stage / "error.txt"
            message = failure.read_text(encoding="utf-8") if failure.is_file() else f"进程退出代码 {process.returncode}"
            raise RuntimeError(f"ONNX 导出失败：{message}")
        if cancelled and cancelled():
            raise Cancelled("ONNX 导出已取消。")
        if destination.exists() or destination.is_symlink():
            raise FileExistsError(f"输出文件已存在：{destination}")
        exported.rename(destination)
    return destination


def _export_in_worker(stage, weights, image_size):
    import onnx
    from ultralytics import YOLO

    staged_weights = stage / "model.pt"
    shutil.copyfile(weights, staged_weights)
    model = YOLO(str(staged_weights))
    if model.task != "detect":
        raise ValueError("ONNX 导出需要目标检测权重。")
    output = Path(model.export(format="onnx", imgsz=image_size, simplify=False, device="cpu"))
    graph = onnx.load(output)
    # Write a checked single-file model even if the exporter used temporary external tensors.
    onnx.external_data_helper.convert_model_from_external_data(graph)
    onnx.checker.check_model(graph)
    onnx.save(graph, stage / "model.onnx")


def worker_main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="BoxLens training worker")
    parser.add_argument("request", type=Path)
    request = parser.parse_args(argv).request
    try:
        parameters = json.loads(request.read_text(encoding="utf-8"))
        if "export_weights" in parameters:
            try:
                _export_in_worker(request.parent, parameters["export_weights"], parameters["image_size"])
            except Exception as error:
                request.with_name("error.txt").write_text(str(error), encoding="utf-8")
                return 1
            return 0
        run = Path(parameters["output"])
        with (run / "training.log").open("a", encoding="utf-8", errors="backslashreplace", buffering=1) as log:
            with redirect_stdout(log), redirect_stderr(log):
                try:
                    _train_in_worker(request)
                except Cancelled:
                    return 130
                except Exception as error:
                    traceback.print_exc()
                    with request.with_name("events.jsonl").open("a", encoding="utf-8", newline="\n") as stream:
                        stream.write(json.dumps({"type": "error", "message": str(error)}, ensure_ascii=False) + "\n")
                    return 1
    except (OSError, ValueError, KeyError):
        return 1
    return 0


if __name__ == "__main__":
    from multiprocessing import freeze_support

    freeze_support()
    raise SystemExit(worker_main())
