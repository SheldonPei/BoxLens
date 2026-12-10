"""Local YOLO detection and class mapping for a reviewable annotation preview."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
import math
import os
from pathlib import Path
import re

from PIL import Image, ImageOps

from .data import Box, Cancelled, Sample, image_signature, validate_box


@dataclass(frozen=True)
class Prediction:
    class_id: int
    score: float
    cx: float
    cy: float
    width: float
    height: float


@dataclass(frozen=True)
class ImagePrediction:
    sample: Sample
    boxes: tuple[Prediction, ...]


@dataclass(frozen=True)
class PredictionSet:
    model_classes: tuple[str, ...]
    predictions: tuple[ImagePrediction, ...]
    skipped: tuple[tuple[str, str], ...] = ()


def propose_mapping(model_classes: Sequence[str], dataset_classes: Sequence[str]) -> dict[int, int]:
    model_names = [name.strip().casefold() for name in model_classes]
    data_names = [name.strip().casefold() for name in dataset_classes]
    model_counts, data_counts = Counter(model_names), Counter(data_names)
    targets = {name: index for index, name in enumerate(data_names) if name and data_counts[name] == 1}
    return {
        index: targets[name]
        for index, name in enumerate(model_names)
        if model_counts[name] == 1 and name in targets
    }


def intersection_over_union(a: Box | Prediction, b: Box | Prediction) -> float:
    if (a.cx, a.cy, a.width, a.height) == (b.cx, b.cy, b.width, b.height):
        return 1.0
    width = min(a.cx + a.width / 2, b.cx + b.width / 2) - max(a.cx - a.width / 2, b.cx - b.width / 2)
    height = min(a.cy + a.height / 2, b.cy + b.height / 2) - max(a.cy - a.height / 2, b.cy - b.height / 2)
    if width <= 0 or height <= 0:
        return 0.0
    intersection = width * height
    union = a.width * a.height + b.width * b.height - intersection
    return min(1.0, intersection / union) if union > 0 else 0.0


def map_predictions(
    result: PredictionSet,
    mapping: Mapping[int, int],
    *,
    class_count: int,
    append: bool = False,
    overlap: float = .8,
) -> dict[str, tuple[Box, ...]]:
    if not 0 < overlap <= 1:
        raise ValueError("去重 IoU 阈值必须大于 0 且不超过 1。")
    changes = {}
    for item in result.predictions:
        sample = item.sample
        if (sample.negative or sample.label_state not in {"missing", "empty", "valid"}
                or sample.image_size is None or any(issue.code == "pair_collision" for issue in sample.issues)):
            continue
        if sample.boxes and not append:
            continue
        accepted = list(sample.boxes)
        for prediction in sorted(item.boxes, key=lambda box: box.score, reverse=True):
            target = mapping.get(prediction.class_id)
            if target is None or not 0 <= prediction.class_id < len(result.model_classes):
                continue
            candidate = Box(target, prediction.cx, prediction.cy, prediction.width, prediction.height)
            if validate_box(candidate, class_count):
                continue
            if any(box.class_id == target and (box == candidate or intersection_over_union(box, candidate) >= overlap)
                   for box in accepted):
                continue
            accepted.append(candidate)
        if len(accepted) > len(sample.boxes):
            changes[sample.key] = tuple(accepted)
    return changes


def _load_detector(path: Path):
    os.environ["YOLO_OFFLINE"] = "true"
    os.environ["YOLO_AUTOINSTALL"] = "false"
    try:
        from ultralytics import YOLO
    except (OSError, ImportError) as exc:
        raise RuntimeError(f"无法导入 AI 推理组件，请安装项目的 AI 依赖并重启程序。{exc}") from exc
    try:
        model = YOLO(str(path), task="detect")
    except Exception as exc:
        raise RuntimeError(f"无法读取模型 {path.name}。请选择兼容 Ultralytics 的目标检测模型。{exc}") from exc
    if model.task != "detect":
        raise ValueError(f"模型任务为 {model.task}，此功能需要 detect 目标检测模型。")
    return model


def read_sample_image(sample: Sample) -> Image.Image:
    if sample.image_size is None:
        raise ValueError("扫描时无法读取图片，请重新扫描。")
    if image_signature(sample.image_path) != sample.image_signature:
        raise ValueError("扫描后图片已变化，请重新扫描。")
    with Image.open(sample.image_path) as image:
        with ImageOps.exif_transpose(image) as oriented:
            if oriented.size != sample.image_size:
                raise ValueError("图片尺寸已变化，请重新扫描。")
            return oriented.convert("RGB")


def _unpack(result) -> tuple[tuple[str, ...], tuple[Prediction, ...]]:
    names = result.names
    if isinstance(names, Mapping) and set(names) != set(range(len(names))):
        raise ValueError("模型类别编号必须从 0 开始并连续排列。")
    classes = tuple(str(names[index]) for index in range(len(names)))
    boxes = result.boxes
    if boxes is None:
        raise ValueError("模型未输出矩形检测框，请选择目标检测模型。")
    predictions = []
    for coords, raw_id, score in zip(boxes.xyxyn.tolist(), boxes.cls.tolist(), boxes.conf.tolist(), strict=True):
        if (not math.isfinite(raw_id) or not float(raw_id).is_integer() or not 0 <= raw_id < len(classes)
                or not 0 <= score <= 1 or not all(math.isfinite(value) for value in coords)):
            continue
        x1, y1, x2, y2 = (max(0.0, min(1.0, float(value))) for value in coords)
        if x2 > x1 and y2 > y1:
            predictions.append(Prediction(int(raw_id), float(score), (x1 + x2) / 2, (y1 + y2) / 2, x2 - x1, y2 - y1))
    return classes, tuple(predictions)


def predict_dataset(
    model_path: Path,
    samples: Iterable[Sample],
    *,
    confidence: float = .25,
    iou: float = .7,
    image_size: int = 640,
    progress: Callable[[int, int, str], None] | None = None,
    cancelled: Callable[[], bool] | None = None,
) -> PredictionSet:
    location = str(model_path).replace("\\", "/")
    extended_local_drive = re.match(r"^//\?/[A-Za-z]:/", location)
    if ((location.startswith("//") and not extended_local_drive)
            or re.match(r"^[A-Za-z][A-Za-z0-9+.\-]+:", location)):
        raise ValueError("请选择本地磁盘上的模型文件。")
    path = Path(model_path).expanduser().resolve()
    if path.suffix.lower() not in {".pt", ".onnx"} or not path.is_file():
        raise ValueError(f"请选择已存在的本地 .pt 或 .onnx 目标检测模型文件：{path}")
    if not 0 <= confidence <= 1 or not 0 <= iou <= 1:
        raise ValueError("置信度和 IoU 阈值必须在 0 到 1 之间。")
    if type(image_size) is not int or image_size < 1:
        raise ValueError("输入尺寸必须是正整数。")

    def check_cancelled():
        if cancelled and cancelled():
            raise Cancelled("AI 推理已取消。")

    check_cancelled()
    items = tuple(samples)
    if progress:
        progress(0, len(items), f"正在加载模型 {path.name}")
    model = _load_detector(path)
    classes: tuple[str, ...] = ()
    predictions = []
    skipped = []
    for index, sample in enumerate(items, start=1):
        check_cancelled()
        try:
            image = read_sample_image(sample)
        except (ValueError, OSError, SyntaxError, Image.DecompressionBombError) as exc:
            skipped.append((sample.key, str(exc)))
        else:
            with image:
                try:
                    result, = model.predict(
                        source=image, device="cpu", conf=confidence, iou=iou, imgsz=image_size,
                        save=False, verbose=False,
                    )
                    backend = getattr(getattr(model, "predictor", None), "model", None)
                    task = getattr(backend, "task", None)
                    if task and task != "detect":
                        raise ValueError(f"模型任务为 {task}，请选择 detect 目标检测模型。")
                    classes, boxes = _unpack(result)
                except Exception as exc:
                    raise RuntimeError(
                        f"模型 {path.name} 在 {sample.key} 上推理失败。请检查 AI 依赖、模型格式及输入尺寸。{exc}"
                    ) from exc
            predictions.append(ImagePrediction(sample, boxes))
        if progress:
            progress(index, len(items), sample.key)
    check_cancelled()
    return PredictionSet(classes, tuple(predictions), tuple(skipped))
