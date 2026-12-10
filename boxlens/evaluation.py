"""Compare test-set detections with the corresponding YOLO labels."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple

from .data import Box, Cancelled, Dataset, Sample, file_digest
from .inference import ImagePrediction, Prediction, intersection_over_union, predict_dataset, propose_mapping


@dataclass(frozen=True)
class EvaluationOptions:
    model: Path
    confidence: float = .25
    match_iou: float = .50
    image_size: int = 640
    class_matching: str = "name"
    missing_as_negative: bool = False


class DetectionCounts(NamedTuple):
    tp: int
    fp: int
    fn: int

    @property
    def precision(self) -> float | None:
        return self.tp / (self.tp + self.fp) if self.tp + self.fp else None

    @property
    def recall(self) -> float | None:
        return self.tp / (self.tp + self.fn) if self.tp + self.fn else None


@dataclass(frozen=True)
class EvaluatedImage:
    sample: Sample
    predictions: tuple[Prediction, ...]
    true_positive_predictions: tuple[Prediction, ...]
    false_positives: tuple[Prediction, ...]
    false_negatives: tuple[Box, ...]

    @property
    def true_positives(self) -> int:
        return len(self.true_positive_predictions)


@dataclass(frozen=True)
class EvaluationResult:
    source: Path
    root: Path
    options: EvaluationOptions
    classes: tuple[str, ...]
    model_classes: tuple[str, ...]
    class_mapping: tuple[tuple[int, int], ...]
    images: tuple[EvaluatedImage, ...]
    skipped: tuple[tuple[str, str], ...]
    image_directories: tuple[Path, ...] = ()

    @property
    def counts(self) -> DetectionCounts:
        return DetectionCounts(
            sum(item.true_positives for item in self.images),
            sum(len(item.false_positives) for item in self.images),
            sum(len(item.false_negatives) for item in self.images),
        )


def _exported_negatives(root: Path) -> set[str]:
    try:
        with (root / "split_manifest.csv").open(encoding="utf-8-sig", newline="") as stream:
            return {row["output"] for row in csv.DictReader(stream)
                    if row.get("review") == "confirmed_negative" and row.get("output")}
    except (OSError, UnicodeError, csv.Error):
        return set()


def _skip_reason(sample: Sample, options: EvaluationOptions, *, exported_negative: bool) -> str:
    for issue in sample.issues:
        if issue.code in {"broken_image", "pair_collision", "split_conflict"}:
            return issue.message
    if sample.label_state == "invalid":
        return "标签存在无效行或无法读取。"
    if sample.label_state == "missing" and not (options.missing_as_negative or sample.negative or exported_negative):
        return "缺少标签且未确认为负样本。"
    try:
        if file_digest(sample.label_path) != sample.label_digest:
            return "标签在扫描后发生变化，请重新扫描后再评估。"
    except OSError as error:
        return f"无法读取标签：{error}"
    return ""


def _compare(item: ImagePrediction, mapping: dict[int, int], match_iou: float) -> EvaluatedImage:
    labels = item.sample.boxes
    unmatched = dict(enumerate(labels))
    predictions = tuple(sorted(item.boxes, key=lambda box: box.score, reverse=True))
    true_positives = []
    false_positives = []
    for prediction in predictions:
        target = mapping.get(prediction.class_id)
        best_index = None
        best_iou = 0.0
        for index, box in unmatched.items():
            if box.class_id == target:
                overlap = intersection_over_union(prediction, box)
                if overlap >= match_iou and overlap > best_iou:
                    best_index, best_iou = index, overlap
        if best_index is None:
            false_positives.append(prediction)
        else:
            true_positives.append(prediction)
            del unmatched[best_index]
    return EvaluatedImage(item.sample, predictions, tuple(true_positives), tuple(false_positives),
                          tuple(unmatched.values()))


def evaluate_dataset(dataset: Dataset, options: EvaluationOptions, *, standalone=False, progress=None,
                     cancelled=None) -> EvaluationResult:
    """Evaluate the test split, or an explicitly selected, unpartitioned test folder."""
    if not 0 <= options.confidence <= 1 or not 0 < options.match_iou <= 1:
        raise ValueError("置信度应为 0 到 1，匹配 IoU 应大于 0 且不超过 1。")
    if type(options.image_size) is not int or options.image_size < 1:
        raise ValueError("输入尺寸必须是正整数。")
    if options.class_matching not in {"name", "id"}:
        raise ValueError("请选择按类别名称或编号匹配。")

    def check_cancelled():
        if cancelled and cancelled():
            raise Cancelled("测试集评估已取消。")

    check_cancelled()
    samples = tuple(sample for sample in dataset.samples if sample.split == "test")
    if not samples and standalone and all(not sample.split for sample in dataset.samples):
        samples = dataset.samples
    if not samples:
        raise ValueError("没有找到测试集图片。请选择含 test 划分的 YAML，或选择独立的测试集文件夹。")

    eligible, skipped = [], []
    if progress:
        progress(0, 0, "核对测试集标签")
    exported_negatives = set()
    if not options.missing_as_negative and any(sample.label_state == "missing" and not sample.negative for sample in samples):
        exported_negatives = _exported_negatives(dataset.root)
    for sample in samples:
        check_cancelled()
        confirmed = (bool(exported_negatives) and sample.image_path.is_relative_to(dataset.root)
                     and sample.image_path.relative_to(dataset.root).as_posix() in exported_negatives)
        reason = _skip_reason(sample, options, exported_negative=confirmed)
        if reason:
            skipped.append((sample.key, reason))
        else:
            eligible.append(sample)

    if eligible:
        output = predict_dataset(options.model, eligible, confidence=options.confidence, image_size=options.image_size,
                                 progress=progress, cancelled=cancelled)
        model_classes = output.model_classes
        skipped.extend(output.skipped)
        if options.class_matching == "name":
            mapping = propose_mapping(model_classes, dataset.classes)
        else:
            mapping = {index: index for index in range(min(len(model_classes), len(dataset.classes)))}
        images = []
        for item in output.predictions:
            check_cancelled()
            images.append(_compare(item, mapping, options.match_iou))
    else:
        model_classes, mapping, images = (), {}, []
    check_cancelled()
    return EvaluationResult(dataset.source, dataset.root, options, dataset.classes, model_classes,
                            tuple(mapping.items()), tuple(images), tuple(sorted(skipped)), dataset.image_directories)
