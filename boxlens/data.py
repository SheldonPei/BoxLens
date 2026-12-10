"""Read local YOLO Detection datasets and validate their annotations."""

from __future__ import annotations

import hashlib
import math
import os
import re
import stat
from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass, replace
from pathlib import Path, PureWindowsPath

import yaml
from PIL import Image, ImageOps


_IMAGE_SUFFIXES = {".bmp", ".jpeg", ".jpg", ".png"}
_SPLITS = ("train", "val", "test")
_LABEL_CONTENT_ISSUES = {
    "empty_label", "missing_label", "label_read_error", "invalid_encoding", "invalid_row",
    "invalid_class", "invalid_coordinates", "duplicate_box",
}


@dataclass(frozen=True)
class Box:
    class_id: int
    cx: float
    cy: float
    width: float
    height: float


@dataclass(frozen=True)
class Issue:
    code: str
    path: str
    message: str
    sample_key: str | None = None
    line: int | None = None
    severity: str = "warning"


@dataclass(frozen=True)
class Sample:
    key: str
    image_path: Path
    label_path: Path
    split: str
    boxes: tuple[Box, ...]
    label_state: str
    image_size: tuple[int, int] | None
    image_signature: str
    label_digest: str | None
    negative: bool = False
    issues: tuple[Issue, ...] = ()


@dataclass(frozen=True)
class Dataset:
    source: Path
    root: Path
    classes: tuple[str, ...]
    samples: tuple[Sample, ...]
    issues: tuple[Issue, ...]
    image_directories: tuple[Path, ...] = ()


class Cancelled(RuntimeError):
    """A background operation was cancelled before it could finish."""


def file_digest(path: str | Path) -> str | None:
    try:
        with Path(path).open("rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest()
    except FileNotFoundError:
        return None


def image_signature(path: str | Path) -> str:
    metadata = Path(path).stat()
    return f"{metadata.st_size}:{metadata.st_mtime_ns}"


def validate_box(box: Box, class_count: int) -> str | None:
    if type(box.class_id) is not int or not 0 <= box.class_id < class_count:
        return f"类别编号必须在 0 到 {class_count - 1} 之间。"
    cx, cy, width, height = box.cx, box.cy, box.width, box.height
    if not all(math.isfinite(value) for value in (cx, cy, width, height)):
        return "坐标必须是有限数字。"
    if not (0 < width <= 1 and 0 < height <= 1):
        return "宽度和高度必须大于 0 且不超过 1。"
    if not (0 < cx < 1 and 0 < cy < 1):
        return "中心坐标必须位于图片内部。"
    # Edge calculations from normalized pixel coordinates can incur rounding.
    tolerance = math.ulp(1.0)
    if min(cx - width / 2, cy - height / 2) < -tolerance or max(
        cx + width / 2, cy + height / 2
    ) > 1 + tolerance:
        return "检测框边缘超出图片。"
    return None


def encode_boxes(boxes: Iterable[Box], class_count: int) -> bytes:
    lines = []
    seen: set[Box] = set()
    for line, box in enumerate(boxes, 1):
        error = validate_box(box, class_count)
        if error:
            raise ValueError(f"第 {line} 行：{error}")
        if box in seen:
            raise ValueError(f"第 {line} 行：检测框重复。")
        seen.add(box)
        lines.append(f"{box.class_id} {box.cx} {box.cy} {box.width} {box.height}\n")
    return "".join(lines).encode("ascii")


def _clip_rounded_box(box: Box) -> Box:
    # Independent rounding of six-decimal YOLO coordinates can move an edge by 0.75e-6.
    left, top = box.cx - box.width / 2, box.cy - box.height / 2
    right, bottom = box.cx + box.width / 2, box.cy + box.height / 2
    overflow = max(-left, -top, right - 1, bottom - 1)
    if not 0 < overflow <= 0.75e-6 + math.ulp(1.0):
        return box
    left, top = max(0, left), max(0, top)
    right, bottom = min(1, right), min(1, bottom)
    return Box(box.class_id, (left + right) / 2, (top + bottom) / 2, right - left, bottom - top)


def _read_labels(
    path: Path, key: str, class_count: int
) -> tuple[tuple[Box, ...], str, str | None, list[Issue]]:
    def issue(code: str, message: str, line: int | None = None) -> Issue:
        return Issue(code, str(path), message, key, line, "error")

    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return (), "missing", None, []
    except OSError as error:
        return (), "invalid", None, [issue("label_read_error", f"无法读取标签：{error}")]

    boxes: list[Box] = []
    seen: set[Box] = set()
    issues: list[Issue] = []
    for number, raw_line in enumerate(raw.splitlines(), 1):
        try:
            fields = raw_line.decode("utf-8-sig" if number == 1 else "utf-8").split()
        except UnicodeDecodeError:
            issues.append(issue("invalid_encoding", "该行不是有效的 UTF-8 文本。", number))
            continue
        if not fields:
            continue
        if len(fields) != 5:
            issues.append(issue("invalid_row", "每行必须包含类别编号和四个坐标。", number))
            continue
        try:
            class_id = int(fields[0]) if re.fullmatch(r"[+-]?[0-9]+", fields[0]) else -1
        except ValueError:
            class_id = -1
        if not 0 <= class_id < class_count:
            issues.append(issue("invalid_class", f"类别编号无效：{fields[0]}", number))
            continue
        try:
            box = Box(class_id, *(float(field) for field in fields[1:]))
        except ValueError:
            issues.append(issue("invalid_coordinates", "坐标必须是数字。", number))
            continue
        error = validate_box(box, class_count)
        if error == "检测框边缘超出图片。":
            box = _clip_rounded_box(box)
            error = validate_box(box, class_count)
        if error:
            issues.append(issue("invalid_coordinates", error, number))
        elif box in seen:
            issues.append(issue("duplicate_box", "该检测框与前面的检测框完全相同。", number))
        else:
            boxes.append(box)
            seen.add(box)
    state = "invalid" if issues else "valid" if boxes else "empty"
    return tuple(boxes), state, hashlib.sha256(raw).hexdigest(), issues


def _read_names(data: object) -> tuple[str, ...]:
    if isinstance(data, dict):
        indexed = {}
        for key, name in data.items():
            if type(key) is int or isinstance(key, str) and re.fullmatch(r"[0-9]+", key):
                index = int(key)
            else:
                raise ValueError("names 的类别编号必须为整数。")
            if index in indexed:
                raise ValueError(f"names 中的类别编号重复：{index}")
            indexed[index] = name
        if set(indexed) != set(range(len(indexed))):
            raise ValueError("names 的类别编号必须从 0 开始连续排列。")
        data = [indexed[index] for index in range(len(indexed))]
    if not isinstance(data, list) or not data or any(
        not isinstance(name, str) or not name.strip() for name in data
    ):
        raise ValueError("names 必须包含非空的类别名称。")
    return tuple(name.strip() for name in data)


def _numbered_classes(count: object) -> list[str] | None:
    if type(count) is int and 1 <= count <= 10_000:
        return [f"class_{index}" for index in range(count)]
    return None


def _read_yaml(path: Path) -> dict:
    try:
        parsed = yaml.safe_load(path.read_text(encoding="utf-8-sig"))
    except (UnicodeError, yaml.YAMLError) as error:
        raise ValueError(f"无法读取 YAML：{error}") from error
    if not isinstance(parsed, dict):
        raise ValueError("YAML 文件必须包含字段映射。")
    return parsed


def _read_classes(
    config: dict,
    root: Path,
    preferred: Path,
    labels: Path | None,
    classes_file: str | Path | None,
) -> tuple[tuple[str, ...], Path | None]:
    if classes_file is None and "names" in config:
        names = config["names"]
        return _read_names(names if names is not None else _numbered_classes(config.get("nc"))), None
    if classes_file is not None:
        path = Path(classes_file).resolve()
    else:
        candidates = (
            root / "classes.txt",
            (labels or root / "labels") / "classes.txt",
            preferred.parent / "classes.txt",
            preferred / "classes.txt",
        )
        path = next(
            (
                candidate for candidate in candidates
                if _directory_exists(candidate.parent, root)
                and _regular_file(candidate)
            ),
            candidates[0],
        )
        if not _directory_exists(path.parent, root) or not _regular_file(path):
            names = _numbered_classes(config.get("nc"))
            if names is not None:
                return tuple(names), None
            raise ValueError(f"未找到类别表：{path}")
    try:
        if path.suffix.casefold() in {".yaml", ".yml"}:
            return _read_names(_read_yaml(path).get("names")), path
        names = path.read_text(encoding="utf-8-sig").splitlines()
    except FileNotFoundError as error:
        raise ValueError(f"未找到类别表：{path}") from error
    return _read_names([name for name in names if name.strip()]), path


def _absolute(path: str | Path) -> Path:
    return Path(os.path.abspath(path))


def _local_path(base: Path, value: object) -> Path:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"数据集路径无效：{value!r}")
    value = value.strip()
    if "://" in value or value.startswith("//") or PureWindowsPath(value).drive.startswith("\\\\"):
        raise ValueError(f"只支持本地数据集路径：{value}")
    path = Path(value)
    if path.drive and not path.is_absolute():
        raise ValueError(f"请使用完整的绝对路径：{value}")
    path = _absolute(base / path)
    for component in _path_components(path, base):
        try:
            metadata = component.lstat()
        except FileNotFoundError:
            break
        if _is_link(component, metadata):
            raise ValueError(f"YAML 路径经过符号链接或重解析点：{component}")
    return path


def _path_key(path: Path) -> str:
    return path.as_posix().casefold()


def _is_link(path: Path, metadata: os.stat_result) -> bool:
    return path.is_symlink() or bool(
        getattr(metadata, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def _path_components(path: Path, base: Path) -> Iterator[Path]:
    if not path.is_relative_to(base):
        base = Path(path.anchor)
    current = base
    yield current
    for part in path.relative_to(base).parts:
        current /= part
        yield current


def _directory_exists(path: Path, base: Path) -> bool:
    for component in _path_components(path, base):
        try:
            metadata = component.lstat()
        except OSError:
            return False
        if _is_link(component, metadata) or not stat.S_ISDIR(metadata.st_mode):
            return False
    return True


def _regular_file(path: Path) -> bool:
    try:
        metadata = path.lstat()
    except OSError:
        return False
    return stat.S_ISREG(metadata.st_mode) and not _is_link(path, metadata)


def _walk(
    directory: Path,
    check_cancel: Callable[[], None],
    *,
    skip_labels: bool = False,
) -> Iterator[Path]:
    try:
        metadata = directory.lstat()
    except FileNotFoundError:
        return
    if not stat.S_ISDIR(metadata.st_mode) or _is_link(directory, metadata):
        return
    for folder, subdirs, files in os.walk(directory):
        check_cancel()
        parent = Path(folder)
        subdirs[:] = [
            name for name in subdirs
            if not (skip_labels and name.casefold() == "labels")
            and not _is_link(parent / name, (parent / name).lstat())
        ]
        for name in files:
            check_cancel()
            path = parent / name
            metadata = path.lstat()
            if stat.S_ISREG(metadata.st_mode) and not _is_link(path, metadata):
                yield path


def _images_at(
    path: Path, root: Path, check_cancel: Callable[[], None], metadata_files: set[Path], *, skip_missing=False,
) -> Iterator[Path]:
    if path.is_dir():
        yield from (
            image for image in _walk(path.resolve(), check_cancel, skip_labels=True)
            if image.suffix.lower() in _IMAGE_SUFFIXES
        )
    elif path.is_file() and path.suffix.lower() in _IMAGE_SUFFIXES:
        yield path.resolve()
    elif path.is_file() and path.suffix.lower() == ".txt":
        metadata_files.add(path.resolve())
        for entry in path.read_text(encoding="utf-8-sig").splitlines():
            check_cancel()
            if not entry.strip():
                continue
            image = _local_path(path.parent, entry)
            if not image.is_file() and not entry.strip().startswith(("./", "../", ".\\", "..\\")):
                image = _local_path(root, entry)
            if not image.is_file() or image.suffix.lower() not in _IMAGE_SUFFIXES:
                if skip_missing:
                    continue
                raise ValueError(f"图片清单 {path} 中的文件不可用：{entry}")
            yield image.resolve()
    else:
        raise ValueError(f"图片路径不存在或格式不受支持：{path}")


def _key_base(root: Path, preferred: Path, images: Iterable[Path]) -> Path | None:
    paths = list(images)
    if all(image.is_relative_to(preferred) for image in paths):
        return preferred
    if all(image.is_relative_to(root) for image in paths):
        return root
    try:
        return Path(os.path.commonpath([root, *(image.parent for image in paths)]))
    except ValueError:
        return None


def _sample_key(image: Path, base: Path | None) -> str:
    if base is not None:
        return image.relative_to(base).as_posix()
    volume = image.drive.rstrip(":").replace("\\", "/").strip("/")
    return f"{volume}/{image.relative_to(image.anchor).as_posix()}"


def _label_target(image: Path, root: Path, key: str, labels: Path | None) -> tuple[Path, Path]:
    if labels is not None:
        return labels / Path(key).with_suffix(".txt"), labels
    base = root if image.is_relative_to(root) else Path(image.anchor)
    parts = image.relative_to(base).parts
    for index, part in enumerate(parts[:-1]):
        if part.casefold() == "images":
            directory = base.joinpath(*parts[:index], "labels")
            return directory.joinpath(*parts[index + 1:]).with_suffix(".txt"), directory
    directory = root / "labels"
    return directory / Path(key).with_suffix(".txt"), directory


def _label_access(path: Path, root: Path) -> tuple[bool, str | None]:
    """Check containment and file types without creating directories or probing writes."""
    base = root if path.is_relative_to(root) else Path(path.anchor)
    relative = path.relative_to(base)
    if any(
        PureWindowsPath(part).is_reserved() or part.endswith((" ", "."))
        or any(character in part for character in '<>:"|?*')
        for part in relative.parts
    ):
        return False, "标签路径包含 Windows 保留名称或字符。"
    for current in _path_components(path, base):
        try:
            metadata = current.lstat()
        except FileNotFoundError:
            if not os.access(current.parent, os.W_OK):
                return True, "标签目录为只读。"
            return True, None
        except OSError as error:
            return False, f"无法检查标签路径：{error}"
        if _is_link(current, metadata):
            return False, "标签路径经过符号链接或重解析点。"
        if current == path:
            if not stat.S_ISREG(metadata.st_mode):
                return False, "标签路径已被其他类型的文件占用。"
            if not (metadata.st_mode & stat.S_IWRITE) or not os.access(path.parent, os.W_OK):
                return True, "标签文件为只读。"
        elif not stat.S_ISDIR(metadata.st_mode):
            return False, "标签路径的上级位置已被文件占用。"
    return True, None


def dataset_config_path(source: Path, *, discover: bool = True) -> Path | None:
    if source.is_file() and source.suffix.casefold() in {".yaml", ".yml"}:
        return source
    if discover and source.is_dir():
        return next((source / name for name in ("data.yaml", "data.yml") if _regular_file(source / name)), None)
    return None


def _review_label(sample: Sample, negative_signature: str | None) -> Sample:
    negative = (
        sample.image_size is not None and sample.label_state in {"missing", "empty"}
        and bool(sample.image_signature) and sample.image_signature == negative_signature
        and not any(issue.code == "pair_collision" for issue in sample.issues)
    )
    issues = sample.issues
    if not negative and sample.label_state in {"missing", "empty"}:
        code, message = (
            ("missing_label", "缺少标签文件。") if sample.label_state == "missing"
            else ("empty_label", "标签文件为空。")
        )
        issues = (*issues, Issue(code, str(sample.label_path), message, sample.key))
    return replace(sample, negative=negative, issues=issues)


def refresh_sample_label(dataset: Dataset, sample: Sample, negative_signature: str | None) -> Dataset:
    """Update the label and its diagnostics while retaining the existing image index."""
    boxes, state, digest, diagnostics = _read_labels(sample.label_path, sample.key, len(dataset.classes))
    previous = tuple(issue for issue in sample.issues if issue.code not in _LABEL_CONTENT_ISSUES)
    updated = _review_label(
        replace(sample, boxes=boxes, label_state=state, label_digest=digest, issues=(*previous, *diagnostics)),
        negative_signature,
    )
    samples = tuple(updated if current.key == sample.key else current for current in dataset.samples)
    orphan_issues = tuple(issue for issue in dataset.issues if issue.sample_key is None)
    issues = orphan_issues + tuple(issue for current in samples for issue in current.issues)
    return replace(dataset, samples=samples, issues=issues)


def scan_dataset(
    source: str | Path,
    *,
    image_root: str | Path | None = None,
    label_root: str | Path | None = None,
    classes_file: str | Path | None = None,
    negatives: Mapping[str, str] | None = None,
    find_duplicates: bool = False,
    only_split: str | None = None,
    verify_images: bool = True,
    progress: Callable[[int, int, str], None] | None = None,
    cancelled: Callable[[], bool] | None = None,
) -> Dataset:
    """Index a local dataset, optionally loading images and labels only for the requested split."""
    def check_cancel() -> None:
        if cancelled is not None and cancelled():
            raise Cancelled("扫描已取消。")

    if only_split is not None and only_split not in _SPLITS:
        raise ValueError(f"无效的数据集划分：{only_split}")
    check_cancel()
    source = Path(source).resolve()
    config: dict = {}
    metadata_files: set[Path] = set()
    automatic = image_root is None and label_root is None and classes_file is None
    config_path = dataset_config_path(source, discover=automatic)
    if source.is_dir():
        root = source.parent if source.name.casefold() == "images" and image_root is None else source
    elif config_path is None:
        raise ValueError(f"请选择数据集目录或 YAML 文件：{source}")
    if config_path is not None:
        config = _read_yaml(config_path)
        split_base = _local_path(config_path.parent, config.get("path", ".")).resolve()
        root = split_base.parent if split_base.name.casefold() == "images" else split_base
        metadata_files.add(config_path)

    explicit_images = Path(image_root).resolve() if image_root is not None else None
    explicit_labels = Path(label_root).resolve() if label_root is not None else None
    preferred = explicit_images or root / "images"
    classes, class_path = _read_classes(config, root, preferred, explicit_labels, classes_file)
    if class_path is not None:
        metadata_files.add(class_path)

    images: dict[str, tuple[Path, str]] = {}
    conflicts: set[str] = set()
    image_directories: set[Path] = set()
    declared_splits = [(split, config.get(split, config.get("validation") if split == "val" else None)) for split in _SPLITS]
    declared_splits = [(split, value) for split, value in declared_splits if value not in (None, "", [])]
    if image_root is None and declared_splits:
        for split, value in declared_splits:
            other_split = only_split is not None and split != only_split
            paths = value if isinstance(value, list) else [value]
            for entry in paths:
                check_cancel()
                try:
                    path = _local_path(split_base, entry)
                    if not other_split and path.is_dir():
                        image_directories.add(path)
                    for image in _images_at(path, split_base, check_cancel, metadata_files, skip_missing=other_split):
                        identity = str(image)
                        existing = images.setdefault(identity, (image, split))
                        if existing[1] != split:
                            conflicts.add(identity)
                            if split == only_split:
                                images[identity] = image, split
                except (OSError, ValueError):
                    # Other splits contribute identities, but unavailable train/val data cannot block testing.
                    if not other_split:
                        raise
    else:
        directory = (
            preferred if explicit_images is not None or _directory_exists(preferred, root) else root
        )
        if not _directory_exists(directory, root):
            raise ValueError(f"图片目录不存在：{directory}")
        image_directories.add(directory)
        for image in _walk(directory, check_cancel, skip_labels=True):
            if image.suffix.lower() in _IMAGE_SUFFIXES:
                images[str(image)] = (image, "")

    protected = {_path_key(path) for path in metadata_files}

    base = _key_base(root, preferred, (image for image, _ in images.values()))
    pending = []
    targets: dict[str, int] = defaultdict(int)
    roots = set()
    if only_split is None:
        roots.add(explicit_labels or root / "labels")
        if explicit_labels is None:
            roots.update(root / split / "labels" for split in _SPLITS)
    for image, assigned_split in images.values():
        check_cancel()
        key = _sample_key(image, base)
        inferred_split = key.split("/", 1)[0].casefold()
        split = assigned_split or (inferred_split if inferred_split in _SPLITS else "")
        target, label_dir = _label_target(image, root, key, explicit_labels)
        targets[_path_key(target)] += 1
        if only_split is not None and split != only_split:
            continue
        roots.add(label_dir if only_split is None else target.parent)
        pending.append((key, image, split, target))
    pending.sort(key=lambda item: (item[0].casefold(), item[0]))

    indexed_labels: dict[str, list[Path]] = defaultdict(list)
    seen_labels: set[str] = set()
    for directory in sorted(roots, key=lambda value: (_path_key(value), str(value))):
        if not _directory_exists(directory, root):
            continue
        files = _walk(directory, check_cancel) if only_split is None else directory.iterdir()
        for path in files:
            if only_split is not None:
                check_cancel()
            if path.suffix.lower() != ".txt" or str(path) in seen_labels:
                continue
            identity = _path_key(path)
            if only_split is None or (identity in targets and _regular_file(path)):
                indexed_labels[identity].append(path)
                seen_labels.add(str(path))
    issues = [
        Issue("orphan_label", str(path), "找不到此标签对应的图片。")
        for identity, paths in sorted(indexed_labels.items())
        if identity not in targets and identity not in protected
        for path in sorted(paths, key=str)
    ]

    samples = []
    duplicates: dict[str, list[int]] = defaultdict(list)
    if progress is not None:
        progress(0, len(pending), "正在扫描图片和标签")
    for done, (key, image_path, split, expected) in enumerate(pending, 1):
        check_cancel()
        identity = _path_key(expected)
        matches = sorted(indexed_labels.get(identity, ()), key=str)
        label_path = matches[0] if matches else expected
        sample_issues = []
        if str(image_path) in conflicts:
            sample_issues.append(Issue("split_conflict", str(image_path), "图片出现在多个划分中。", key))
        readable, pair_error = _label_access(label_path, root)
        issue_code = "read_only_label" if readable else "pair_collision"
        if identity in protected:
            readable = False
            issue_code = "pair_collision"
            pair_error = "标签路径与类别表或数据集配置文件冲突。"
        elif targets[identity] > 1 or len(matches) > 1:
            issue_code = "pair_collision"
            pair_error = "多张图片或多个标签使用了同一个标签路径。"
        if pair_error:
            severity = "warning" if issue_code == "read_only_label" else "error"
            sample_issues.append(Issue(issue_code, str(label_path), pair_error, key, severity=severity))
        if readable:
            boxes, state, digest, label_issues = _read_labels(label_path, key, len(classes))
            sample_issues.extend(label_issues)
        else:
            boxes, state, digest = (), "invalid", None

        signature = ""
        try:
            signature = image_signature(image_path)
            with Image.open(image_path) as image:
                width, height = image.size
                if verify_images:
                    with ImageOps.exif_transpose(image) as oriented:
                        size = oriented.size
                else:
                    # PNG getexif() otherwise decodes the pixel data when the header has no EXIF.
                    exif_data = image.info.get("exif")
                    orientation = 1
                    if exif_data:
                        exif = Image.Exif()
                        exif.load(exif_data)
                        orientation = exif.get(274, 1)
                    size = ((height, width) if orientation in (5, 6, 7, 8) else (width, height))
            if find_duplicates:
                digest_image = file_digest(image_path)
                if digest_image is not None:
                    duplicates[digest_image].append(len(samples))
        except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as error:
            size = None
            sample_issues.append(
                Issue("broken_image", str(image_path), f"无法读取图片：{error}", key, severity="error")
            )
        sample = Sample(key, image_path, label_path, split, boxes, state, size, signature, digest,
                        issues=tuple(sample_issues))
        samples.append(_review_label(sample, negatives.get(key) if negatives is not None else None))
        if progress is not None:
            progress(done, len(pending), key)
    check_cancel()

    for indexes in duplicates.values():
        if len(indexes) > 1:
            for index in indexes:
                sample = samples[index]
                issue = Issue(
                    "duplicate_image", str(sample.image_path),
                    f"与组内其他图片的文件内容完全相同，共 {len(indexes)} 张。", sample.key,
                )
                samples[index] = replace(sample, issues=(*sample.issues, issue))
    issues.extend(issue for sample in samples for issue in sample.issues)
    return Dataset(source, root, classes, tuple(samples), tuple(issues), tuple(sorted(image_directories)))
