"""Plan reproducible YOLO splits and publish a checked copy on the output volume."""

from __future__ import annotations

import csv
import hashlib
import random
import shutil
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory

import yaml

from .data import Cancelled, Dataset, Sample, image_signature


SPLITS = ("train", "val", "test")


@dataclass(frozen=True)
class Assignment:
    sample: Sample
    split: str
    group: str = ""


@dataclass(frozen=True)
class SplitPlan:
    entries: tuple[Assignment, ...]
    excluded: tuple[tuple[str, str], ...]
    missing_groups: int = 0


def load_groups(path: Path) -> dict[str, str]:
    groups = {}
    with Path(path).open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames or not {"path", "group"} <= set(reader.fieldnames):
            raise ValueError("分组 CSV 必须包含 path 和 group 两列。")
        for line, row in enumerate(reader, start=2):
            key = (row.get("path") or "").strip().replace("\\", "/")
            group = (row.get("group") or "").strip()
            if not key or not group:
                raise ValueError(f"分组 CSV 第 {line} 行缺少路径或组标识。")
            key = _relative_path(key).as_posix().casefold()
            if key in groups:
                raise ValueError(f"分组 CSV 第 {line} 行的图片路径重复。")
            groups[key] = group
    return groups


def _relative_path(key: str) -> PurePosixPath:
    path = PurePosixPath(key)
    if path.is_absolute() or not path.parts or any(
        part == ".." or ":" in part or "\\" in part or part.rstrip(" .") != part
        for part in path.parts
    ):
        raise ValueError(f"无效的相对路径：{key}")
    return path


def _quotas(count: int, ratios: tuple[int, ...]) -> list[int]:
    remainders = [divmod(count * ratio, 100) for ratio in ratios]
    counts = [number for number, _ in remainders]
    order = sorted(range(len(ratios)), key=lambda index: (-remainders[index][1], index))
    for index in order[:count - sum(counts)]:
        counts[index] += 1
    for index, ratio in enumerate(ratios):
        if ratio and not counts[index]:
            donor = max(range(len(counts)), key=counts.__getitem__)
            counts[donor] -= 1
            counts[index] = 1
    return counts


def plan_split(dataset: Dataset, ratios=(80, 10, 10), seed=42, groups=None, include_unreviewed=True) -> SplitPlan:
    ratios = tuple(ratios)
    if len(ratios) != 3 or any(type(ratio) is not int or ratio < 0 for ratio in ratios):
        raise ValueError("请填写三个非负整数比例。")
    if sum(ratios) != 100 or not all(ratios[:2]):
        raise ValueError("比例之和必须为 100，训练集与验证集比例必须大于 0。")
    enabled = [index for index, ratio in enumerate(ratios) if ratio]
    eligible = []
    excluded = []
    for sample in sorted(dataset.samples, key=lambda item: item.key.casefold()):
        if sample.image_size is None:
            excluded.append((sample.key, "图片无法读取"))
        elif sample.label_state == "invalid" or any(issue.code == "pair_collision" for issue in sample.issues):
            excluded.append((sample.key, "标签或配对异常"))
        elif not sample.boxes and not sample.negative and not include_unreviewed:
            excluded.append((sample.key, "无框图片待复核"))
        else:
            eligible.append(sample)
    if len(eligible) < len(enabled):
        raise ValueError(f"可用样本只有 {len(eligible)} 张，每个启用的集合至少需要一张。")
    rng = random.Random(seed)
    quotas = _quotas(len(eligible), ratios)
    if groups is None:
        rng.shuffle(eligible)
        entries = []
        start = 0
        for split, size in zip(SPLITS, quotas):
            entries.extend(Assignment(sample, split) for sample in eligible[start:start + size])
            start += size
        return SplitPlan(tuple(entries), tuple(excluded))

    groups_by_key = {key.casefold(): value for key, value in groups.items()}
    grouped = defaultdict(list)
    missing = 0
    for sample in eligible:
        name = groups_by_key.get(sample.key.casefold(), "")
        if not name:
            missing += 1
        grouped[(bool(name), name or sample.key)].append(sample)
    if len(grouped) < len(enabled):
        raise ValueError(f"只有 {len(grouped)} 个可分配的组，每个启用的集合至少需要一组。")
    ordered = list(grouped.items())
    rng.shuffle(ordered)
    ordered.sort(key=lambda group: -len(group[1]))
    entries = []
    actual = [0, 0, 0]
    for position, ((named, name), samples) in enumerate(ordered):
        empty = [index for index in enabled if not actual[index]]
        choices = empty if len(ordered) - position == len(empty) else enabled
        index = max(choices, key=lambda item: (quotas[item] - actual[item], -item))
        actual[index] += len(samples)
        entries.extend(Assignment(sample, SPLITS[index], name if named else "") for sample in samples)
    return SplitPlan(tuple(entries), tuple(excluded), missing)


def _export_paths(entries):
    used = {split: set() for split in SPLITS}
    result = []
    for entry in entries:
        if entry.split not in used:
            raise ValueError(f"无效的数据集划分：{entry.split}")
        sample = entry.sample
        key = _relative_path(sample.key)
        if len(key.parts) > 1 and key.parts[0].casefold() == sample.split:
            key = PurePosixPath(*key.parts[1:])
        original = key
        counter = 1
        taken = used[entry.split]
        while key.with_suffix(".txt").as_posix().casefold() in taken:
            counter += 1
            key = original.with_name(f"{original.stem}_{counter}{original.suffix}")
        taken.add(key.with_suffix(".txt").as_posix().casefold())
        result.append((entry, Path("images", entry.split, *key.parts), Path("labels", entry.split, *key.with_suffix(".txt").parts)))
    return result


def _original_label(sample: Sample) -> bytes | None:
    try:
        contents = sample.label_path.read_bytes()
    except FileNotFoundError:
        contents = None
    digest = hashlib.sha256(contents).hexdigest() if contents is not None else None
    if digest != sample.label_digest:
        raise ValueError(f"标签在预览后发生变化：{sample.key}。请重新扫描后再导出。")
    return contents


def export_dataset(dataset, entries, destination, *, classes=None, overrides=None, manifest=True, progress=None, cancelled=None) -> Path:
    """Copy indexed image/label pairs to a new directory after checking their revisions."""
    destination = Path(destination).absolute()
    if destination.is_symlink():
        raise FileExistsError(f"输出路径已存在：{destination}")
    destination = destination.resolve()
    if destination.exists():
        raise FileExistsError(f"输出目录已存在：{destination}")
    if destination.is_relative_to(dataset.root.resolve()):
        raise ValueError("请选择源数据集目录之外的输出路径。")
    if not destination.parent.is_dir():
        raise ValueError("请选择一个已存在的上级输出目录。")
    entries = tuple(entries)
    if not entries:
        raise ValueError("当前没有可导出的图片。")
    paths = _export_paths(entries)
    required = 0
    for entry, _, _ in paths:
        if cancelled and cancelled():
            raise Cancelled("已取消导出")
        sample = entry.sample
        required += sample.image_path.stat().st_size
        if sample.label_digest is not None:
            required += sample.label_path.stat().st_size
    overrides = overrides or {}
    required += sum(len(value) for value in overrides.values() if value is not None)
    if shutil.disk_usage(destination.parent).free < required:
        raise OSError("输出磁盘的可用空间不足。")
    names = tuple(classes) if classes is not None else dataset.classes
    subset_files = {"train", "val"} | {entry.split for entry in entries}
    with TemporaryDirectory(prefix=".boxlens-", dir=destination.parent) as temp:
        stage = Path(temp) / "dataset"
        for split in subset_files:
            (stage / "images" / split).mkdir(parents=True)
            (stage / "labels" / split).mkdir(parents=True)
        rows = []
        for index, (entry, image_out, label_out) in enumerate(paths):
            if cancelled and cancelled():
                raise Cancelled("已取消导出")
            sample = entry.sample
            if progress:
                progress(index, len(paths), sample.key)
            if image_signature(sample.image_path) != sample.image_signature:
                raise ValueError(f"图片在预览后发生变化：{sample.key}。请重新扫描后再导出。")
            label = _original_label(sample)
            if sample.key in overrides:
                label = overrides[sample.key]
            output_image = stage / image_out
            output_image.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(sample.image_path, output_image)
            if image_signature(sample.image_path) != sample.image_signature:
                raise ValueError(f"图片在复制时发生变化：{sample.key}")
            if label is not None:
                output_label = stage / label_out
                output_label.parent.mkdir(parents=True, exist_ok=True)
                output_label.write_bytes(label)
            state = "positive"
            if not label or not label.strip():
                state = "confirmed_negative" if sample.negative else "unreviewed"
            rows.append((sample.key, image_out.as_posix(), entry.split, entry.group, state))
        indexes = {key: f"images/{key}" for key in SPLITS if key in subset_files}
        indexes["names"] = dict(enumerate(names))
        (stage / "data.yaml").write_text(yaml.safe_dump(indexes, allow_unicode=True, sort_keys=False), encoding="utf-8")
        if manifest:
            with (stage / "split_manifest.csv").open("w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.writer(handle)
                writer.writerow(("path", "output", "split", "group", "review"))
                writer.writerows(rows)
        if cancelled and cancelled():
            raise Cancelled("已取消导出")
        if destination.exists():
            raise FileExistsError(f"输出目录已存在：{destination}")
        stage.rename(destination)
    if progress:
        progress(len(paths), len(paths), "导出完成")
    return destination
