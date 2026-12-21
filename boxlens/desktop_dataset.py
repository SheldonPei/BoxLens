"""Dataset workflows for the Electron desktop process."""

from collections import Counter
import csv
from dataclasses import asdict, replace
from functools import wraps
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import RLock
from time import monotonic
from uuid import uuid4

from .data import Box, Cancelled, file_digest, image_signature, refresh_sample_label, scan_dataset
from .operations import export_batch, history, plan_batch, plan_edit, restore_operation, write_in_place
from .split import SPLITS, create_dataset, export_dataset, find_similar_images, find_split_duplicates, load_groups, plan_split
from .state import Project, load_negatives, save_negatives


_lock = RLock()
_project = None
_dataset = None
_revision = 0
_duplicates = False
_batch_preview = None
_split_preview = None


def current_project():
    with _lock:
        if _project is None:
            raise ValueError("请先打开数据集。")
        return _project


def current_dataset():
    with _lock:
        if _dataset is None:
            raise ValueError("请先打开数据集。")
        return _dataset


def _state_dir(project):
    root = Path(os.getenv("LOCALAPPDATA") or Path.home()) / "BoxLens" / "BoxLens" / "projects"
    return project.state_dir(root)


def current_state_dir():
    return _state_dir(current_project())


def project_context():
    with _lock:
        project = current_project()
        return project, _state_dir(project)


def _replace_dataset(project, dataset):
    global _project, _dataset, _revision, _batch_preview, _split_preview
    _project, _dataset = project, dataset
    _revision += 1
    _batch_preview = _split_preview = None


def _run_locked(function):
    @wraps(function)
    def run(args, emit, cancelled):
        with _lock:
            if cancelled():
                raise Cancelled("任务已取消。")
            if args.get("revision", _revision) != _revision:
                raise ValueError("数据集已更新，请重新选择后再操作。")
            return function(args, emit, cancelled)

    return run


with_dataset_lock = _run_locked


def _progress(emit):
    last_report = 0.0

    def progress(done, total, message):
        nonlocal last_report
        now = monotonic()
        if done != 0 and done != total and now - last_report < 0.06:
            return
        last_report = now
        emit({"type": "progress", "done": done, "total": total, "message": str(message)})

    return progress


def _status(sample):
    if (sample.image_size is None or sample.label_state == "invalid" or
            any(issue.code == "pair_collision" for issue in sample.issues)):
        return "invalid"
    if sample.negative:
        return "negative"
    return "annotated" if sample.label_state == "valid" else sample.label_state


def _sample_row(sample, detailed=False):
    width, height = sample.image_size or (0, 0)
    result = {"id": sample.key, "name": sample.image_path.name, "path": sample.image_path,
              "width": width, "height": height, "status": _status(sample), "boxCount": len(sample.boxes),
              "split": sample.split}
    if detailed:
        issue_codes = {issue.code for issue in sample.issues}
        result.update(boxes=[asdict(box) for box in sample.boxes], labelPath=sample.label_path,
                      labelState=sample.label_state, negative=sample.negative,
                      issues=[asdict(issue) for issue in sample.issues],
                      writable=bool(sample.image_size) and not issue_codes.intersection({"read_only_label", "pair_collision"}))
    return result


def _summary():
    dataset = current_dataset()
    statuses = Counter(_status(sample) for sample in dataset.samples)
    splits = Counter(sample.split for sample in dataset.samples if sample.split)
    images = dataset.image_directories[0] if len(dataset.image_directories) == 1 else dataset.root / "images"
    labels = current_project().label_root or dataset.root / "labels"
    return {"source": dataset.source, "projectId": current_state_dir().name, "root": dataset.root, "name": dataset.root.name,
            "images": images, "labels": labels, "imageDirectories": dataset.image_directories,
            "classes": dataset.classes, "total": len(dataset.samples), "issueCount": len(dataset.issues),
            "boxes": sum(len(sample.boxes) for sample in dataset.samples), "annotated": statuses["annotated"],
            "missing": statuses["missing"], "empty": statuses["empty"], "invalid": statuses["invalid"],
            "negative": statuses["negative"], "splits": dict(splits), "revision": _revision,
            "samples": [_sample_row(sample, detailed=True) for sample in dataset.samples[:36]]}


def _scan(project, emit, cancelled, *, verify=False, duplicates=False):
    return scan_dataset(project.source, **project.scan_options(), negatives=load_negatives(_state_dir(project)),
                        find_duplicates=duplicates, verify_images=verify, progress=_progress(emit), cancelled=cancelled)


def _open(args, emit, cancelled):
    global _duplicates
    values = tuple(Path(args[key]).expanduser().resolve() if args.get(key) else None
                   for key in ("path", "images", "labels", "classesFile"))
    source, images, labels, classes = values
    if source is None and images is None:
        raise ValueError("请选择数据集目录、YAML 文件或图片目录。")
    project = Project(source or images, images, labels, classes)
    dataset = _scan(project, emit, cancelled)
    _replace_dataset(project, dataset)
    _duplicates = False
    return _summary()


def _create(args, emit, cancelled):
    classes = args.get("classes", ())
    if isinstance(classes, str):
        classes = tuple(name.strip() for name in classes.splitlines() if name.strip())
    images = args.get("images", ())
    if not classes or not images:
        raise ValueError("请选择图片并填写至少一个类别。")
    destination = create_dataset(images, classes, Path(args["destination"]),
                                 progress=_progress(emit), cancelled=cancelled)
    return _open({"path": destination}, emit, lambda: False)


def _close(_args, _emit, _cancelled):
    global _duplicates
    _replace_dataset(None, None)
    _duplicates = False


@_run_locked
def refresh_dataset(args, emit, cancelled):
    global _duplicates
    project = current_project()
    duplicates = args.get("duplicates", _duplicates)
    dataset = _scan(project, emit, cancelled, verify=args.get("verify", False), duplicates=duplicates)
    _replace_dataset(project, dataset)
    _duplicates = duplicates
    return _summary()


def _page(values, args):
    offset = max(0, int(args.get("offset", 0)))
    limit = max(1, min(500, int(args.get("limit", 100))))
    return values[offset:offset + limit]


def _matching_samples(args):
    query = str(args.get("query", "")).strip().casefold()
    status = args.get("status")
    split = args.get("split")
    return [sample for sample in current_dataset().samples if query in sample.key.casefold()
            and (not status or _status(sample) == status) and (not split or sample.split == split)]


def _list(args, _emit, _cancelled):
    matching = _matching_samples(args)
    return {"total": len(matching), "samples": [_sample_row(sample) for sample in _page(matching, args)]}


def _sample(id_):
    for sample in current_dataset().samples:
        if sample.key == id_:
            return sample
    raise ValueError("当前数据集中找不到此图片。")


def _image(args, _emit, _cancelled):
    return _sample_row(_sample(args["id"]), detailed=True)


def _updated_sample(sample, negative_signature):
    dataset = refresh_sample_label(current_dataset(), sample, negative_signature)
    _replace_dataset(current_project(), dataset)
    return {"project": _summary(), "sample": _sample_row(_sample(sample.key), detailed=True)}


def _save(args, emit, cancelled):
    sample = _sample(args["id"])
    boxes = tuple(Box(box["class_id"], box["cx"], box["cy"], box["width"], box["height"]) for box in args["boxes"])
    plan = plan_edit(current_dataset(), sample, boxes, resolve_invalid=args.get("resolveInvalid", False))
    if plan.skipped:
        raise ValueError(plan.skipped[0][1])
    directory = current_state_dir()
    if plan.changes:
        result = write_in_place(plan, directory, progress=_progress(emit), cancelled=cancelled)
        if result.pending and cancelled():
            raise Cancelled("已取消保存标注。")
        if result.failed or result.pending:
            raise ValueError(result.messages[0] if result.messages else "标注写入未完成。")
    negatives = load_negatives(directory)
    if boxes and negatives.pop(sample.key, None) is not None:
        save_negatives(directory, negatives)
    return _updated_sample(sample, negatives.get(sample.key))


def _review(args, _emit, _cancelled):
    sample = _sample(args["id"])
    confirm = bool(args.get("confirm"))
    if sample.image_size is None or sample.label_state not in {"missing", "empty"}:
        raise ValueError("仅能复核可读取且没有标签框的图片。")
    if image_signature(sample.image_path) != sample.image_signature or file_digest(sample.label_path) != sample.label_digest:
        raise ValueError("文件在扫描后发生变化。请重新扫描后再确认。")
    directory = current_state_dir()
    negatives = load_negatives(directory)
    if confirm:
        negatives[sample.key] = sample.image_signature
    else:
        negatives.pop(sample.key, None)
    save_negatives(directory, negatives)
    return _updated_sample(sample, negatives.get(sample.key))


def _selected_issues(args):
    query = str(args.get("query", "")).strip().casefold()
    code = args.get("code")
    issues = current_dataset().issues
    selected = [issue for issue in issues if (not code or code == issue.code)
                and (query in issue.path.casefold() or query in issue.message.casefold())]
    return issues, selected


def _issues(args, _emit, _cancelled):
    issues, selected = _selected_issues(args)
    return {"total": len(selected), "counts": dict(Counter(issue.code for issue in issues)),
            "issues": [asdict(issue) for issue in _page(selected, args)]}


def _save_quality(args, _emit, cancelled):
    _, issues = _selected_issues(args)
    destination = Path(args["destination"])
    with NamedTemporaryFile(prefix=".boxlens-", suffix=".tmp", dir=destination.parent,
                            encoding="utf-8-sig", mode="w", newline="", delete=False) as handle:
        temporary = Path(handle.name)
    try:
        with temporary.open(encoding="utf-8-sig", mode="w", newline="") as handle:
            csv_writer = csv.writer(handle)
            csv_writer.writerow(("路径", "问题", "行", "说明"))
            for issue in issues:
                if cancelled():
                    raise Cancelled("质检报告导出已取消。")
                csv_writer.writerow((issue.path, issue.code, issue.line, issue.message))
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)
    return {"path": destination}


def _similar(args, emit, cancelled):
    method = args.get("method", "phash")
    pairs, skipped, truncated = find_similar_images(current_dataset().samples, method=method,
                                                    threshold=args.get("threshold", 6),
                                                    progress=_progress(emit), cancelled=cancelled)
    return {"pairs": [{"a": _sample_row(a), "b": _sample_row(b), "score": score} for a, b, score in pairs],
            "skipped": skipped, "truncated": truncated}


def _batch(args, emit, cancelled):
    global _batch_preview
    plan = plan_batch(current_dataset(), args["action"],
                      keys=[item.key for item in _matching_samples(args)] if args.get("scope") == "filtered" else args.get("ids"),
                      source=args.get("source"), target=args.get("target"), name=args.get("name", ""),
                      order=args.get("order"), progress=_progress(emit), cancelled=cancelled)
    token = uuid4().hex
    _batch_preview = (token, plan)
    return {"token": token, "total": len(plan.changes), "skippedTotal": len(plan.skipped), "classes": plan.classes,
            "changes": [{"id": change.sample.key, "before": change.before_count, "after": change.after_count,
                         "delete": change.after is None} for change in plan.changes[:500]],
            "skipped": plan.skipped[:100], "allowInPlace": plan.action not in {"rename_class", "merge_classes", "reorder_classes"}}


def _get_preview(preview, args):
    if not preview or preview[0] != args.get("token"):
        raise ValueError("预览已失效，请重新生成。")
    return preview[1]


def _batch_apply(args, emit, cancelled):
    plan = _get_preview(_batch_preview, args)
    progress = _progress(emit)
    if not args.get("inPlace", False):
        return {"path": export_batch(current_dataset(), plan, Path(args["destination"]),
                                     progress=progress, cancelled=cancelled)}
    result = write_in_place(plan, current_state_dir(), progress=progress, cancelled=cancelled)
    return {"project": refresh_dataset({}, emit, lambda: False), "result": result}


def _history(_args, _emit, _cancelled):
    return {"operations": history(current_state_dir())}


def _restore(args, emit, cancelled):
    result = restore_operation(current_state_dir(), args["id"], progress=_progress(emit), cancelled=cancelled)
    return {"project": refresh_dataset({}, emit, lambda: False), "result": result}


def _split_summary(token, plan, args):
    selected = [entry for entry in plan.entries if not args.get("split") or entry.split == args["split"]]
    counts = {split: {"images": 0, "boxes": 0, "negatives": 0} for split in SPLITS}
    classes = {split: set() for split in SPLITS}
    for entry in plan.entries:
        counts[entry.split]["images"] += 1
        counts[entry.split]["boxes"] += len(entry.sample.boxes)
        counts[entry.split]["negatives"] += int(entry.sample.negative)
        classes[entry.split].update(box.class_id for box in entry.sample.boxes)
    for split in SPLITS:
        counts[split]["classes"] = len(classes[split])
    return {"token": token, "counts": counts, "total": len(selected), "excludedTotal": len(plan.excluded),
            "excluded": plan.excluded[:100], "missingGroups": plan.missing_groups,
            "entries": [{"id": entry.sample.key, "split": entry.split, "group": entry.group,
                         "boxes": len(entry.sample.boxes)} for entry in _page(selected, args)]}


def _split(args, emit, cancelled):
    global _split_preview
    _progress(emit)(0, 0, "生成划分预览")
    groups = load_groups(Path(args["groups"])) if args.get("groups") else None
    ratios = args.get("ratios", (80, 10, 10))
    plan = plan_split(current_dataset(), ratios, args.get("seed", 42), groups,
                      args.get("includeUnreviewed", True), stratify=args.get("stratify", False), cancelled=cancelled)
    token = uuid4().hex
    _split_preview = (token, plan, tuple(split for split, ratio in zip(SPLITS, ratios) if ratio))
    return _split_summary(token, plan, args)


def _split_list(args, _emit, _cancelled):
    return _split_summary(args["token"], _get_preview(_split_preview, args), args)


def _split_move(args, _emit, _cancelled):
    global _split_preview
    plan = _get_preview(_split_preview, args)
    enabled = _split_preview[2]
    key, destination = args["id"], args["destination"]
    if destination not in enabled:
        raise ValueError("请选择已启用的数据划分。")
    origin = next((entry for entry in plan.entries if entry.sample.key == key), None)
    if origin is None:
        raise ValueError("此图片不在当前划分预览中。")
    entries = tuple(replace(entry, split=destination) if (entry.sample.key == key or
                    (origin.group and entry.group == origin.group)) else entry for entry in plan.entries)
    if {entry.split for entry in entries} != set(enabled):
        raise ValueError("每个启用的集合至少需要一张图片。")
    updated = replace(plan, entries=entries)
    _split_preview = (args["token"], updated, enabled)
    return _split_summary(args["token"], updated, args)


def _split_check(args, emit, cancelled):
    plan = _get_preview(_split_preview, args)
    pairs, skipped, truncated = find_split_duplicates(plan.entries, progress=_progress(emit), cancelled=cancelled)
    return {"pairs": [{"a": {**_sample_row(a.sample), "split": a.split},
                       "b": {**_sample_row(b.sample), "split": b.split}, "score": score} for a, b, score in pairs],
            "skipped": skipped, "truncated": truncated}


def _split_export(args, emit, cancelled):
    plan = _get_preview(_split_preview, args)
    path = export_dataset(current_dataset(), plan.entries, Path(args["destination"]),
                          progress=_progress(emit), cancelled=cancelled)
    return {"path": path, "yaml": path / "data.yaml"}


COMMANDS = {f"dataset.{name}": _run_locked(function) for name, function in {
    "open": _open, "create": _create, "close": _close, "list": _list, "image": _image,
    "save": _save, "review": _review, "issues": _issues, "qualityExport": _save_quality, "similar": _similar,
    "batch": _batch, "batchApply": _batch_apply, "history": _history, "restore": _restore,
    "split": _split, "splitList": _split_list, "splitMove": _split_move,
    "splitCheck": _split_check, "splitExport": _split_export,
}.items()}
COMMANDS["dataset.refresh"] = refresh_dataset
