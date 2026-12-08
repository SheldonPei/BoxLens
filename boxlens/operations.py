"""Read-only YOLO previews, atomic per-label writes, and persistent undo."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import datetime, timezone
import errno
import hashlib
import json
import os
from pathlib import Path
import stat
from tempfile import NamedTemporaryFile
import time
from uuid import UUID, uuid4

from .data import Box, Cancelled, Dataset, Sample, encode_boxes, file_digest, image_signature


@dataclass(frozen=True)
class LabelChange:
    sample: Sample
    before: bytes | None
    after: bytes | None
    before_count: int
    after_count: int


@dataclass(frozen=True)
class BatchPlan:
    action: str
    classes: tuple[str, ...]
    changes: tuple[LabelChange, ...]
    skipped: tuple[tuple[str, str], ...]
    mapping: tuple[tuple[int, int], ...] = ()


@dataclass(frozen=True)
class OperationResult:
    operation_id: str
    action: str
    timestamp: str
    applied: int
    failed: int
    pending: int
    messages: tuple[str, ...]
    restorable: bool


_RENUMBER = {"merge_classes", "reorder_classes"}
_GLOBAL = {"rename_class"} | _RENUMBER
_LOCAL = {"clear", "delete_file", "drop_class", "reclassify"}


def _digest(contents):
    return None if contents is None else hashlib.sha256(contents).hexdigest()


def _safe_label_path(path):
    if path.suffix.lower() != ".txt":
        raise ValueError(f"标签路径必须为 TXT 文件：{path}")
    for part in (path, *path.parents):
        try:
            metadata = part.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(metadata.st_mode) or getattr(metadata, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError(f"标签路径经过链接：{part}")


def _source(sample, resolve_invalid):
    if any(issue.code == "pair_collision" for issue in sample.issues):
        raise ValueError("标签配对冲突，无法确定安全的写入路径。")
    if sample.image_size is None:
        raise ValueError("图片无法读取。")
    if sample.label_state == "invalid" and not resolve_invalid:
        raise ValueError("标签含异常行，请先核对标注。")
    _safe_label_path(sample.label_path)
    if image_signature(sample.image_path) != sample.image_signature:
        raise ValueError("图片在扫描后发生变化。")
    try:
        before = sample.label_path.read_bytes()
    except FileNotFoundError:
        before = None
    if _digest(before) != sample.label_digest:
        raise ValueError("标签在扫描后发生变化。")
    return before


def _preview(samples, action, classes, transform, *, mapping=(),
             resolve_invalid=False, progress=None, cancelled=None):
    changes = []
    skipped = []
    if progress:
        progress(0, len(samples), "准备预览")
    for index, sample in enumerate(samples, start=1):
        if cancelled and cancelled():
            raise Cancelled("已取消预览")
        try:
            before = _source(sample, resolve_invalid)
            boxes = transform(sample)
            if boxes is None:
                after = None
                count = 0
            else:
                count = len(boxes)
                create_empty = before is None and action in {"edit", "ai"}
                if boxes == sample.boxes and not (resolve_invalid or create_empty or action == "clear"):
                    after = before
                else:
                    after = encode_boxes(boxes, len(classes))
            if before != after:
                changes.append(LabelChange(sample, before, after, len(sample.boxes), count))
        except (OSError, ValueError) as error:
            if action in _RENUMBER:
                raise ValueError(f"{sample.key}：{error}") from error
            skipped.append((sample.key, str(error)))
        if progress:
            progress(index, len(samples), sample.key)
    return BatchPlan(action, tuple(classes), tuple(changes), tuple(skipped), mapping)


def plan_edit(dataset: Dataset, sample: Sample, boxes: Sequence[Box], *, resolve_invalid=False) -> BatchPlan:
    if sample not in dataset.samples:
        raise ValueError("此图片不属于当前扫描结果。")
    boxes = tuple(boxes)
    return _preview((sample,), "edit", dataset.classes, lambda _: boxes,
                    resolve_invalid=resolve_invalid)


def _selected(dataset, keys):
    if keys is None:
        return dataset.samples
    wanted = set(keys)
    selected = tuple(sample for sample in dataset.samples if sample.key in wanted)
    unknown = wanted.difference(sample.key for sample in selected)
    if unknown:
        raise ValueError(f"图片不属于当前扫描结果：{', '.join(sorted(unknown))}")
    return selected


def plan_predictions(dataset: Dataset, updates: Mapping[str, Sequence[Box]], *, progress=None, cancelled=None) -> BatchPlan:
    return _preview(_selected(dataset, updates), "ai", dataset.classes,
                    lambda sample: tuple(updates[sample.key]), progress=progress, cancelled=cancelled)


def plan_batch(dataset: Dataset, action: str, *, keys=None, source=None, target=None,
               name="", order=None, progress=None, cancelled=None) -> BatchPlan:
    if action not in _LOCAL | _GLOBAL:
        raise ValueError(f"未知批量操作：{action}")
    classes = list(dataset.classes)
    ids = range(len(classes))
    samples = _selected(dataset, keys)
    if action in _GLOBAL:
        if len(samples) != len(dataset.samples):
            raise ValueError("类别表操作必须覆盖全部样本。")
        for issue in dataset.issues:
            if issue.code == "orphan_label":
                raise ValueError(f"请先处理未配对标签：{issue.path}")
    if action in {"drop_class", "reclassify", "rename_class", "merge_classes"} and (type(source) is not int or source not in ids):
        raise ValueError("请选择一个有效的源类别编号。")
    if action in {"reclassify", "merge_classes"} and (type(target) is not int or target not in ids or target == source):
        raise ValueError("请选择与源类别不同的有效目标类别。")

    remap = dict(zip(ids, ids))
    if action == "rename_class":
        name = name.strip()
        if not name or len(name.splitlines()) != 1:
            raise ValueError("请输入单行类别名称。")
        classes[source] = name
    elif action == "reorder_classes":
        order = tuple(order) if order is not None else ()
        if any(type(i) is not int for i in order) or sorted(order) != list(ids):
            raise ValueError("新顺序必须包含每个原类别编号且各出现一次。")
        classes = [classes[index] for index in order]
        remap = {original: new for new, original in enumerate(order)}
    elif action == "merge_classes":
        del classes[source]
        remap = {original: original - int(original > source) for original in ids}
        remap[source] = remap[target]
    elif action == "reclassify":
        remap[source] = target

    def transformed(sample):
        if action == "delete_file":
            return None
        if action == "clear":
            return ()
        if action == "drop_class":
            return tuple(box for box in sample.boxes if box.class_id != source)
        if action == "rename_class":
            return sample.boxes
        return tuple(replace(box, class_id=remap[box.class_id]) for box in sample.boxes)

    mapping = tuple(sorted(remap.items())) if action in _GLOBAL else ()
    return _preview(samples, action, classes, transformed,
                    mapping=mapping, progress=progress, cancelled=cancelled)


def export_batch(dataset: Dataset, plan: BatchPlan, destination, *, progress=None, cancelled=None) -> Path:
    from .split import Assignment, export_dataset

    indexed = {sample.key: sample for sample in dataset.samples}
    overrides = {}
    for change in plan.changes:
        if indexed.get(change.sample.key) != change.sample:
            raise ValueError(f"预览与当前扫描结果不匹配：{change.sample.key}")
        overrides[change.sample.key] = change.after
    entries = (Assignment(sample, sample.split or "train") for sample in dataset.samples)
    return export_dataset(dataset, entries, destination, classes=plan.classes, overrides=overrides,
                          progress=progress, cancelled=cancelled)


def _atomic_write(path: Path, data: bytes, *, before_replace=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = None
    try:
        with NamedTemporaryFile(dir=path.parent, prefix=".boxlens-", suffix=".tmp", delete=False) as stream:
            temp = Path(stream.name)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        if before_replace is not None:
            before_replace()
        os.replace(temp, path)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def _set_label(path, data, expected, sample=None):
    def verify_target():
        _compare_label(path, expected)
        if sample and image_signature(sample.image_path) != sample.image_signature:
            raise ValueError("图片在预览后发生变化。")

    if data is None:
        verify_target()
        path.unlink()
    else:
        _atomic_write(path, data, before_replace=verify_target)


def _compare_label(path, expected):
    _safe_label_path(path)
    if file_digest(path) != expected:
        raise ValueError("标签指纹不符，文件已在外部修改。")


def _json_write(path, record):
    _atomic_write(path, json.dumps(record, ensure_ascii=False).encode("utf-8"))


def _json_read(path):
    return json.loads(path.read_text(encoding="utf-8"))


@contextmanager
def _write_lock(state, cancelled):
    state.mkdir(parents=True, exist_ok=True)
    with (state / "write.lock").open("a+b") as stream:
        # Both locks belong to the open file descriptor. The OS releases them on process exit.
        while True:
            try:
                if os.name == "nt":
                    import msvcrt
                    stream.seek(0)
                    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError as error:
                if error.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                    raise
                if cancelled and cancelled():
                    raise Cancelled("已取消等待写任务")
                time.sleep(0.1)
        try:
            yield
        finally:
            if os.name == "nt":
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(stream, fcntl.LOCK_UN)


def _status(folder, index, state, message=""):
    _json_write(folder / f"{index}.json", {"state": state, "message": message})


def _entry_status(folder, index, entry):
    try:
        record = _json_read(folder / f"{index}.json")
    except FileNotFoundError:
        return "pending", ""
    state, message = record["state"], record["message"]
    if state in {"writing", "restoring"}:
        path = Path(entry["path"])
        try:
            _safe_label_path(path)
            actual = file_digest(path)
        except (OSError, ValueError) as error:
            return "uncertain", str(error)
        if actual == entry["after"]:
            return "applied", ""
        if actual == entry["before"]:
            return ("restored" if state == "restoring" else "pending"), ""
        return "uncertain", "写入中断后检测到外部修改。"
    return state, message


def _summary(journal, statuses):
    states = [state for state, _ in statuses]
    messages = [f"{key}：{msg}" for key, msg in journal["skipped"]]
    messages.extend(f"{entry['key']}：{msg}" for entry, (_, msg) in zip(journal["entries"], statuses) if msg)
    return OperationResult(journal["id"], journal["action"], journal["time"],
                           sum(s in {"applied", "restored", "restore_error"} for s in states),
                           states.count("failed") + states.count("uncertain"),
                           states.count("pending"), tuple(messages),
                           any(s in {"applied", "restore_error", "uncertain"} for s in states))


def _read_statuses(folder, journal):
    return [_entry_status(folder, index, entry) for index, entry in enumerate(journal["entries"])]


def write_in_place(plan: BatchPlan, state_dir, *, progress=None, cancelled=None) -> OperationResult:
    if plan.action in _GLOBAL:
        raise ValueError("类别表操作需要导出完整副本。")
    state = Path(state_dir)
    with _write_lock(state, cancelled):
        operation_id = uuid4().hex
        folder = state / "operations" / operation_id
        entries = [{"key": c.sample.key, "path": str(c.sample.label_path.absolute()),
                    "before": _digest(c.before), "after": _digest(c.after)} for c in plan.changes]
        journal = {"id": operation_id, "action": plan.action,
                   "time": datetime.now(timezone.utc).isoformat(), "entries": entries, "skipped": plan.skipped}
        _json_write(folder / "operation.json", journal)
        statuses = [("pending", "")] * len(entries)
        if progress:
            progress(0, len(entries), "准备写入")
        for index, (entry, change) in enumerate(zip(entries, plan.changes)):
            if cancelled and cancelled():
                break
            path = Path(entry["path"])
            try:
                if any(issue.code == "read_only_label" for issue in change.sample.issues):
                    raise ValueError("标签为只读，可导出到新副本。")
                _compare_label(path, entry["before"])
                if image_signature(change.sample.image_path) != change.sample.image_signature:
                    raise ValueError("图片在预览后发生变化。")
                if change.before is not None:
                    _atomic_write(folder / f"{index}.bak", change.before)
                _status(folder, index, "writing")
                _set_label(path, change.after, entry["before"], change.sample)
            except (OSError, ValueError) as error:
                status = ("failed", str(error))
            else:
                status = ("applied", "")
            _status(folder, index, *status)
            statuses[index] = status
            if progress:
                progress(index + 1, len(entries), entry["key"])
        return _summary(journal, statuses)


def history(state_dir) -> tuple[OperationResult, ...]:
    reports = []
    for path in (Path(state_dir) / "operations").glob("*/operation.json"):
        journal = _json_read(path)
        reports.append(_summary(journal, _read_statuses(path.parent, journal)))
    return tuple(sorted(reports, key=lambda result: result.timestamp, reverse=True))


def restore_operation(state_dir, operation_id, *, progress=None, cancelled=None) -> OperationResult:
    if UUID(operation_id).hex != operation_id:
        raise ValueError("无效操作编号。")
    state = Path(state_dir)
    with _write_lock(state, cancelled):
        folder = state / "operations" / operation_id
        journal = _json_read(folder / "operation.json")
        statuses = _read_statuses(folder, journal)
        candidates = [i for i, (status, _) in enumerate(statuses)
                      if status in {"applied", "restore_error", "uncertain"}]
        messages = []
        applied = 0
        if progress:
            progress(0, len(candidates), "准备恢复")
        for done, index in enumerate(candidates, start=1):
            if cancelled and cancelled():
                break
            entry = journal["entries"][index]
            path = Path(entry["path"])
            try:
                _compare_label(path, entry["after"])
                backup = None
                if entry["before"] is not None:
                    backup = (folder / f"{index}.bak").read_bytes()
                    if _digest(backup) != entry["before"]:
                        raise ValueError("原始标签备份的指纹不符。")
                _status(folder, index, "restoring")
                _set_label(path, backup, entry["after"])
            except (OSError, ValueError) as error:
                status = ("restore_error", str(error))
                messages.append(f"{entry['key']}：{error}")
            else:
                status = ("restored", "")
                applied += 1
            _status(folder, index, *status)
            statuses[index] = status
            if progress:
                progress(done, len(candidates), entry["key"])
        return OperationResult(operation_id, "restore", datetime.now(timezone.utc).isoformat(), applied,
                               len(messages), len(candidates) - applied - len(messages), tuple(messages),
                               _summary(journal, statuses).restorable)
