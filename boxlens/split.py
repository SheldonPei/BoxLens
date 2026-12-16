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
from PIL import Image

from .data import Cancelled, Dataset, Sample, _IMAGE_SUFFIXES, _read_names, image_signature
from .inference import read_sample_image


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


def plan_split(dataset: Dataset, ratios=(80, 10, 10), seed=42, groups=None, include_unreviewed=True, *,
               stratify=False, cancelled=None) -> SplitPlan:
    ratios = tuple(ratios)
    if len(ratios) != 3 or any(type(ratio) is not int or ratio < 0 for ratio in ratios):
        raise ValueError("请填写三个非负整数比例。")
    if sum(ratios) != 100 or not all(ratios[:2]):
        raise ValueError("比例之和必须为 100，训练集与验证集比例必须大于 0。")
    enabled = [index for index, ratio in enumerate(ratios) if ratio]
    eligible = []
    excluded = []
    for sample in sorted(dataset.samples, key=lambda item: item.key.casefold()):
        if cancelled and cancelled():
            raise Cancelled("划分已取消。")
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
    if groups is None and not stratify:
        rng.shuffle(eligible)
        entries = []
        start = 0
        for split, size in zip(SPLITS, quotas):
            entries.extend(Assignment(sample, split) for sample in eligible[start:start + size])
            start += size
        return SplitPlan(tuple(entries), tuple(excluded))

    groups_by_key = {key.casefold(): value for key, value in (groups or {}).items()}
    grouped = defaultdict(list)
    missing = 0
    for sample in eligible:
        name = groups_by_key.get(sample.key.casefold(), "")
        if not name and groups is not None:
            missing += 1
        grouped[(bool(name), name or sample.key)].append(sample)
    if len(grouped) < len(enabled):
        raise ValueError(f"只有 {len(grouped)} 个可分配的组，每个启用的集合至少需要一组。")
    ordered = list(grouped.items())
    rng.shuffle(ordered)
    profiles = {}
    totals, opportunities = Counter(), Counter()
    if stratify:
        for key, samples in ordered:
            profile = Counter(class_id for sample in samples for class_id in {box.class_id for box in sample.boxes})
            profiles[key] = profile
            totals.update(profile)
            opportunities.update(profile.keys())
        ordered.sort(key=lambda group: (min((opportunities[c] for c in profiles[group[0]]), default=float("inf")),
                                        -len(group[1])))
    else:
        ordered.sort(key=lambda group: -len(group[1]))
    entries = []
    actual = [0, 0, 0]
    class_counts = [Counter() for _ in SPLITS]
    for position, (key, samples) in enumerate(ordered):
        if cancelled and cancelled():
            raise Cancelled("划分已取消。")
        named, name = key
        empty = [index for index in enabled if not actual[index]]
        choices = empty if len(ordered) - position == len(empty) else enabled
        if stratify:
            profile = profiles[key]
            fitting = [item for item in choices if actual[item] + len(samples) <= quotas[item]]
            choices = fitting or choices

            def score(item):
                coverage = sum(1 / opportunities[c] for c in profile if not class_counts[item][c])
                balance = sum(min(size, max(0, totals[c] * ratios[item] / 100 - class_counts[item][c]))
                              / totals[c] for c, size in profile.items())
                return coverage, balance, quotas[item] - actual[item], -item

            index = max(choices, key=score)
            class_counts[index].update(profile)
        else:
            index = max(choices, key=lambda item: (quotas[item] - actual[item], -item))
        actual[index] += len(samples)
        entries.extend(Assignment(sample, SPLITS[index], name if named else "") for sample in samples)
    return SplitPlan(tuple(entries), tuple(excluded), missing)


def find_split_duplicates(entries, *, progress=None, cancelled=None, limit=500):
    """Find cross-split pairs with similar image structure and colors."""
    # At distance 6 or less, at least one of the seven bands must match.
    bands = ((0, 1023), *((offset, 511) for offset in range(10, 64, 9)))
    indexes = defaultdict(lambda: defaultdict(list))
    fingerprints, pairs, skipped = [], [], []
    for entry in entries:
        if cancelled and cancelled():
            raise Cancelled("近重复检查已取消。")
        if progress:
            progress(len(fingerprints) + len(skipped), len(entries), entry.sample.key)
        try:
            with read_sample_image(entry.sample) as image, image.convert("L") as gray:
                with gray.resize((9, 8), Image.Resampling.LANCZOS) as resized:
                    pixels = list(resized.get_flattened_data() if hasattr(resized, "get_flattened_data")
                                  else resized.getdata())
                with image.resize((8, 8), Image.Resampling.LANCZOS) as thumb:
                    colors = thumb.tobytes()
                ratio = image.width / image.height
        except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as error:
            skipped.append((entry.sample.key, str(error)))
            continue
        fingerprint = 0
        for row in range(8):
            for col in range(8):
                index = row * 9 + col
                fingerprint = (fingerprint << 1) | (pixels[index] > pixels[index + 1])
        keys = tuple((offset, (fingerprint >> offset) & mask) for offset, mask in bands)
        candidates = set()
        for key in keys:
            for split, matches in indexes[key].items():
                if split != entry.split:
                    candidates.update(matches)
        for index in sorted(candidates):
            if cancelled and cancelled():
                raise Cancelled("近重复检查已取消。")
            previous, other_hash, other_colors, other_ratio = fingerprints[index]
            distance = (fingerprint ^ other_hash).bit_count()
            if (distance <= 6 and abs(ratio - other_ratio) <= .05 * max(ratio, other_ratio)
                    and sum(abs(a - b) for a, b in zip(colors, other_colors)) <= 12 * len(colors)):
                pairs.append((previous, entry, distance))
                if len(pairs) >= limit:
                    return tuple(pairs), tuple(skipped), True
        for key in keys:
            indexes[key][entry.split].append(len(fingerprints))
        fingerprints.append((entry, fingerprint, colors, ratio))
    return tuple(pairs), tuple(skipped), False



def find_similar_images(samples, *, method="phash", threshold=6, progress=None, cancelled=None, limit=1000):
    """Find similar image pairs with exact, perceptual hash, SSIM, or color-histogram matching."""
    if method not in {"exact", "phash", "ssim", "histogram"}:
        raise ValueError("不支持的相似度算法。")
    if method == "phash" and not 0 <= threshold <= 64:
        raise ValueError("感知哈希阈值必须在 0 到 64 之间。")
    if method != "phash" and not 0 <= threshold <= 100:
        raise ValueError("相似度阈值必须在 0 到 100 之间。")

    samples = tuple(samples)
    fingerprints, skipped, pairs = [], [], []
    for done, sample in enumerate(samples, 1):
        if cancelled and cancelled():
            raise Cancelled("相似度检测已取消。")
        if progress:
            progress(done - 1, len(samples), sample.key)
        try:
            if method == "exact":
                if sample.image_signature != image_signature(sample.image_path):
                    raise ValueError("图片在数据集扫描后发生变化，请重新扫描。")
                fingerprint = hashlib.sha256(sample.image_path.read_bytes()).digest()
            else:
                with read_sample_image(sample) as image:
                    image = image.resize((64, 64), Image.Resampling.LANCZOS)
                    if method == "phash":
                        gray = image.convert("L").resize((9, 8), Image.Resampling.LANCZOS)
                        pixels = list(gray.get_flattened_data() if hasattr(gray, "get_flattened_data") else gray.getdata())
                        fingerprint = sum((pixels[row * 9 + col] > pixels[row * 9 + col + 1]) << (row * 8 + col)
                                          for row in range(8) for col in range(8))
                    elif method == "ssim":
                        gray = image.convert("L")
                        fingerprint = tuple(gray.get_flattened_data() if hasattr(gray, "get_flattened_data") else gray.getdata())
                    else:
                        pixels = image.convert("RGB").resize((16, 16), Image.Resampling.LANCZOS)
                        fingerprint = tuple(tuple(pixel) for pixel in (pixels.get_flattened_data()
                                                                  if hasattr(pixels, "get_flattened_data")
                                                                  else pixels.getdata()))
        except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as error:
            skipped.append((sample.key, str(error)))
            fingerprints.append(None)
            continue
        for index, previous in enumerate(fingerprints):
            if previous is None:
                continue
            if method == "exact":
                if fingerprint != previous:
                    continue
                score = 100.0
            elif method == "phash":
                score = float((fingerprint ^ previous).bit_count())
                if score > threshold:
                    continue
            elif method == "ssim":
                left, right = fingerprint, previous
                mean_left, mean_right = sum(left) / len(left), sum(right) / len(right)
                variance_left = sum((value - mean_left) ** 2 for value in left) / len(left)
                variance_right = sum((value - mean_right) ** 2 for value in right) / len(right)
                covariance = sum((a - mean_left) * (b - mean_right) for a, b in zip(left, right)) / len(left)
                score = ((2 * mean_left * mean_right + 6.5025) * (2 * covariance + 58.5225) /
                         ((mean_left ** 2 + mean_right ** 2 + 6.5025) * (variance_left + variance_right + 58.5225))) * 100
                if score < threshold:
                    continue
            else:
                score = 100 * sum(1 - sum(abs(a - b) for a, b in zip(left, right)) / (3 * 255)
                                   for left, right in zip(fingerprint, previous)) / len(fingerprint)
                if score < threshold:
                    continue
            pairs.append((samples[index], sample, score))
            if len(pairs) >= limit:
                return tuple(pairs), tuple(skipped), True
        fingerprints.append(fingerprint)
    return tuple(pairs), tuple(skipped), False


def create_dataset(images, classes, destination: Path, *, progress=None, cancelled=None) -> Path:
    """Copy supported images into a new, immediately labelable YOLO folder."""
    classes = _read_names(list(classes))
    sources = tuple(dict.fromkeys(Path(image).resolve() for image in images))
    destination = Path(destination).absolute()
    if not sources or not destination.parent.is_dir():
        raise ValueError("请选择图片和已存在的上级目录。")
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(f"数据集目录已存在：{destination}")
    if any(len(name.splitlines()) != 1 for name in classes):
        raise ValueError("每行只能填写一个类别名称。")
    if len({name.casefold() for name in classes}) != len(classes):
        raise ValueError("类别名称不能重复。")
    used = set()
    with TemporaryDirectory(prefix=".boxlens-create-", dir=destination.parent) as temporary:
        stage = Path(temporary) / "dataset"
        (stage / "images").mkdir(parents=True)
        (stage / "labels").mkdir()
        (stage / "classes.txt").write_text("\n".join(classes) + "\n", encoding="utf-8")
        for index, source in enumerate(sources):
            if cancelled and cancelled():
                raise Cancelled("数据集创建已取消。")
            if source.suffix.lower() not in _IMAGE_SUFFIXES or not source.is_file():
                raise ValueError(f"请选择支持的图片文件：{source}")
            if progress:
                progress(index, len(sources), source.name)
            stem = source.stem
            suffix = 2
            while stem.casefold() in used:
                stem = f"{source.stem}_{suffix}"
                suffix += 1
            used.add(stem.casefold())
            copied = stage / "images" / f"{stem}{source.suffix}"
            shutil.copyfile(source, copied)
            try:
                with Image.open(copied) as picture:
                    picture.load()
            except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as error:
                raise ValueError(f"无法读取图片 {source.name}：{error}") from error
        if cancelled and cancelled():
            raise Cancelled("数据集创建已取消。")
        if destination.exists() or destination.is_symlink():
            raise FileExistsError(f"数据集目录已存在：{destination}")
        stage.rename(destination)
    return destination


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
