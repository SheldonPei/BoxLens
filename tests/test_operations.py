from pathlib import Path

import pytest
from PIL import Image

from boxlens.data import Box, Cancelled, scan_dataset


FIRST = b"0 0.50 0.50 0.25 0.25\r\n"
SECOND = b"1 0.50 0.50 0.25 0.25\r\n"
THIRD = b"2 0.50 0.50 0.25 0.25\r\n"
NEW = Box(1, 0.4, 0.4, 0.2, 0.2)


def project(tmp_path, files):
    root = tmp_path / "零件"
    root.mkdir()
    (root / "classes.txt").write_text("车轮\n外壳\n轴承\n", encoding="utf-8")
    for key, raw in files.items():
        image = root / "images" / key
        image.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (12, 10)).save(image)
        if raw is not None:
            label = root / "labels" / Path(key).with_suffix(".txt")
            label.parent.mkdir(parents=True, exist_ok=True)
            label.write_bytes(raw)
    return scan_dataset(root)


def test_edit_drop_last_and_explicit_delete_preview(tmp_path):
    from boxlens.operations import plan_batch, plan_edit

    dataset = project(tmp_path, {"train/轮.png": FIRST})
    sample, = dataset.samples
    edit, = plan_edit(dataset, sample, [NEW]).changes
    assert edit.before == FIRST
    assert edit.after.split() == [b"1", b"0.4", b"0.4", b"0.2", b"0.2"]
    assert (edit.before_count, edit.after_count) == (1, 1)
    dropped, = plan_batch(dataset, "drop_class", source=0).changes
    assert (dropped.after, dropped.after_count) == (b"", 0)
    assert plan_batch(dataset, "delete_file").changes[0].after is None
    assert plan_batch(dataset, "drop_class", source=2).changes == ()
    assert sample.label_path.read_bytes() == FIRST


def test_scopes_skips_invalid_and_requires_explicit_repair(tmp_path):
    from boxlens.operations import plan_batch, plan_edit, plan_predictions

    dataset = project(tmp_path, {"a.png": FIRST, "bad.png": FIRST + b"oops", "c.png": None})
    a, bad, c = dataset.samples
    a.label_path.write_bytes(SECOND)
    assert plan_edit(dataset, a, [NEW]).skipped[0][0] == a.key
    local = plan_batch(dataset, "clear", keys=[a.key, bad.key])
    assert set(key for key, _ in local.skipped) == {a.key, bad.key}
    assert local.changes == ()
    assert plan_edit(dataset, bad, bad.boxes).skipped
    repair = plan_edit(dataset, bad, bad.boxes, resolve_invalid=True)
    assert repair.changes[0].before == FIRST + b"oops"
    assert b"oops" not in repair.changes[0].after
    ai = plan_predictions(dataset, {bad.key: [NEW], c.key: [NEW]})
    assert ai.action == "ai"
    assert [change.sample.key for change in ai.changes] == [c.key]
    assert ai.changes[0].before is None
    assert ai.skipped[0][0] == bad.key
    assert not c.label_path.exists()


def test_unsafe_pair_never_repaired(tmp_path):
    from boxlens.operations import plan_edit

    dataset = project(tmp_path, {"same.jpg": FIRST, "same.png": FIRST})
    for sample in dataset.samples:
        plan = plan_edit(dataset, sample, [NEW], resolve_invalid=True)
        assert plan.skipped and not plan.changes


def test_write_restore_and_external_change_preserves_bytes(tmp_path):
    from boxlens.operations import history, plan_batch, restore_operation, write_in_place

    dataset = project(tmp_path, {"a.png": FIRST, "轮.png": SECOND, "车.png": THIRD})
    plan = plan_batch(dataset, "delete_file")
    first, stale, conflict = dataset.samples
    stale.label_path.write_bytes(b"edited before commit")
    state = tmp_path / "state"
    result = write_in_place(plan, state)
    assert (result.applied, result.failed, result.pending) == (2, 1, 0)
    assert result.restorable
    assert not first.label_path.exists()
    assert history(state) == (result,)
    assert stale.label_path.read_bytes() == b"edited before commit"
    conflict.label_path.write_bytes(b"edited after commit")
    restored = restore_operation(state, result.operation_id)
    assert (restored.applied, restored.failed) == (1, 1)
    assert first.label_path.read_bytes() == FIRST
    assert conflict.label_path.read_bytes() == b"edited after commit"
    assert all(s.image_path.is_file() for s in dataset.samples)
    assert any(conflict.key in msg for msg in restored.messages)
    conflict.label_path.unlink()
    assert restore_operation(state, result.operation_id).applied == 1
    assert not history(state)[0].restorable


def test_cancel_leaves_pending_items_and_restore_removes_new_label(tmp_path):
    from boxlens.operations import history, plan_batch, restore_operation, write_in_place

    dataset = project(tmp_path, {"a.png": None, "b.png": FIRST})
    events = []
    state = tmp_path / "state"
    progress = lambda done, total, message: events.append(done)
    cancelled = lambda: 1 in events
    with pytest.raises(Cancelled):
        plan_batch(dataset, "clear", progress=progress, cancelled=cancelled)
    events.clear()
    report = write_in_place(plan_batch(dataset, "clear"), state, progress=progress, cancelled=cancelled)
    assert (report.applied, report.failed, report.pending) == (1, 0, 1)
    assert history(state) == (report,)
    assert dataset.samples[0].label_path.read_bytes() == b""
    assert dataset.samples[1].label_path.read_bytes() == FIRST
    assert restore_operation(state, report.operation_id).applied == 1
    assert not dataset.samples[0].label_path.exists()


def test_reconcile_interrupted_replace_before_journal_completion(tmp_path, monkeypatch):
    import os
    from boxlens.operations import history, plan_batch, restore_operation, write_in_place

    dataset = project(tmp_path, {"a.png": FIRST})
    state = tmp_path / "state"
    label = dataset.samples[0].label_path
    replace = os.replace

    def interrupted_replace(src, dest):
        replace(src, dest)
        if Path(dest) == label:
            raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(os, "replace", interrupted_replace)
        with pytest.raises(KeyboardInterrupt):
            write_in_place(plan_batch(dataset, "clear"), state)
    previous, = history(state)
    assert previous.applied == 1 and previous.restorable
    assert restore_operation(state, previous.operation_id).applied == 1
    assert label.read_bytes() == FIRST


@pytest.mark.parametrize("action,options,names,ids,mapping", [
    ("merge_classes", {"source": 0, "target": 2}, ("外壳", "轴承"), [1, 0, 1], ((0, 1), (1, 0), (2, 1))),
    ("reorder_classes", {"order": [2, 0, 1]}, ("轴承", "车轮", "外壳"), [1, 2, 0], ((0, 1), (1, 2), (2, 0))),
    ("rename_class", {"source": 0, "name": "车胎"}, ("车胎", "外壳", "轴承"), [0, 1, 2], ((0, 0), (1, 1), (2, 2))),
])
def test_global_class_copy_reimports_consistently(tmp_path, action, options, names, ids, mapping):
    from boxlens.operations import export_batch, plan_batch, write_in_place

    dataset = project(tmp_path, {"train/a.png": FIRST, "val/b.png": SECOND, "test/c.png": THIRD})
    plan = plan_batch(dataset, action, **options)
    assert plan.classes == names and plan.mapping == mapping
    with pytest.raises(ValueError):
        write_in_place(plan, tmp_path / "state")
    output = export_batch(dataset, plan, tmp_path / "副本")
    copy = scan_dataset(output / "data.yaml")
    assert copy.classes == names
    assert [s.boxes[0].class_id for s in sorted(copy.samples, key=lambda s: s.image_path.name)] == ids
    assert {s.split for s in copy.samples} == {"train", "val", "test"}
    assert (dataset.root / "labels/train/a.txt").read_bytes() == FIRST


def test_global_mapping_rejects_changed_invalid_or_unpaired_labels(tmp_path):
    from boxlens.operations import plan_batch

    dataset = project(tmp_path, {"a.png": FIRST, "b.png": THIRD})
    opts = dict(source=0, target=2)
    with pytest.raises(ValueError):
        plan_batch(dataset, "merge_classes", keys=["a.png"], **opts)
    dataset.samples[1].label_path.write_bytes(b"bad")
    for revision in (dataset, scan_dataset(dataset.root)):
        with pytest.raises(ValueError, match="b.png"):
            plan_batch(revision, "merge_classes", **opts)
    dataset.samples[1].label_path.write_bytes(THIRD)
    orphan = dataset.root / "labels/unpaired.txt"
    orphan.write_bytes(FIRST)
    with pytest.raises(ValueError, match="unpaired"):
        plan_batch(scan_dataset(dataset.root), "reorder_classes", order=[2, 1, 0])


def test_reclassify_preserves_unselected_labels_and_reports_duplicate_output(tmp_path):
    from boxlens.operations import plan_batch

    dataset = project(tmp_path, {"a.png": FIRST, "b.png": FIRST + SECOND, "c.png": FIRST})
    plan = plan_batch(dataset, "reclassify", keys=["a.png", "b.png"], source=0, target=1)
    assert [change.sample.key for change in plan.changes] == ["a.png"]
    assert plan.changes[0].after.split()[0] == b"1"
    assert plan.skipped[0][0] == "b.png"


def test_unchanged_empty_edit_preserves_original_whitespace(tmp_path):
    from boxlens.operations import plan_edit, plan_predictions

    dataset = project(tmp_path, {"空.png": b" \t\r\n"})
    sample, = dataset.samples
    assert not plan_edit(dataset, sample, []).changes
    assert not plan_predictions(dataset, {sample.key: []}).changes


def test_rename_preserves_preexisting_invalid_labels_in_indexed_copy(tmp_path):
    from boxlens.operations import export_batch, plan_batch

    dataset = project(tmp_path, {"ok.png": FIRST, "bad.png": b"bad row"})
    plan = plan_batch(dataset, "rename_class", source=0, name="轮胎")
    assert not plan.changes
    assert plan.skipped[0][0] == "bad.png"
    output = export_batch(dataset, plan, tmp_path / "copy")
    assert (output / "labels/train/bad.txt").read_bytes() == b"bad row"


def test_overlapping_writes_use_only_the_first_valid_preview(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    from boxlens.operations import history, plan_batch, write_in_place

    dataset = project(tmp_path, {"a.png": FIRST})
    clear = plan_batch(dataset, "clear")
    delete = plan_batch(dataset, "delete_file")
    state = tmp_path / "state"
    inside_lock, allow_write = Event(), Event()

    def pause_first(done, total, message):
        if done == 0:
            inside_lock.set()
            assert allow_write.wait(timeout=10)

    with ThreadPoolExecutor(2) as workers:
        first = workers.submit(write_in_place, clear, state, progress=pause_first)
        assert inside_lock.wait(timeout=10)
        second = workers.submit(write_in_place, delete, state)
        allow_write.set()
        assert first.result(timeout=10).applied == 1
        assert second.result(timeout=10).failed == 1
    assert dataset.samples[0].label_path.read_bytes() == b""
    assert len(history(state)) == 2


def test_external_edit_during_temp_file_write_is_preserved(tmp_path, monkeypatch):
    import os
    from boxlens.operations import history, plan_batch, write_in_place

    dataset = project(tmp_path, {"a.png": FIRST})
    path = dataset.samples[0].label_path
    fsync = os.fsync

    def edit_after_temp_flush(fd):
        fsync(fd)
        if any(path.parent.glob(".boxlens-*.tmp")):
            path.write_bytes(b"external edit")

    monkeypatch.setattr(os, "fsync", edit_after_temp_flush)
    result = write_in_place(plan_batch(dataset, "clear"), tmp_path / "state")
    assert result.failed == 1
    assert path.read_bytes() == b"external edit"
    assert not any(path.parent.glob(".boxlens-*.tmp"))
    assert not history(tmp_path / "state")[0].restorable


def test_restore_refuses_corrupted_backup(tmp_path):
    from boxlens.operations import plan_batch, restore_operation, write_in_place

    dataset = project(tmp_path, {"a.png": FIRST})
    state = tmp_path / "state"
    report = write_in_place(plan_batch(dataset, "clear"), state)
    backup, = state.rglob("*.bak")
    backup.write_bytes(b"wrong backup")
    result = restore_operation(state, report.operation_id)
    assert (result.applied, result.failed) == (0, 1)
    assert dataset.samples[0].label_path.read_bytes() == b""


def test_ai_never_labels_a_replaced_image_during_save(tmp_path, monkeypatch):
    import os
    from boxlens.operations import plan_predictions, write_in_place

    dataset = project(tmp_path, {"item.png": FIRST})
    sample, = dataset.samples
    plan = plan_predictions(dataset, {sample.key: [*sample.boxes, NEW]})
    assert (plan.changes[0].before_count, plan.changes[0].after_count) == (1, 2)
    fsync = os.fsync

    def swap_image_after_temp_flush(fd):
        fsync(fd)
        if any(sample.label_path.parent.glob(".boxlens-*.tmp")):
            with sample.image_path.open("ab") as image:
                image.write(b"different image")

    monkeypatch.setattr(os, "fsync", swap_image_after_temp_flush)
    result = write_in_place(plan, tmp_path / "state")
    assert result.failed == 1
    assert sample.label_path.read_bytes() == FIRST
    assert plan_predictions(dataset, {sample.key: [NEW]}).skipped
