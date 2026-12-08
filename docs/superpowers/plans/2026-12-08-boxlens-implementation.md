# BoxLens Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal** Build and verify 框镜（BoxLens）, a Windows desktop toolkit for inspecting, editing, cleaning, and splitting local YOLO Detection datasets.

**Architecture** A PySide6 main window connects annotation, quality, batch, and split views to file-oriented services. Services exchange immutable scan, edit, and split records. Write plans support stale-input checks, staging, and a recovery journal. GUI disk work runs on a background job and reports progress to the Qt event loop.

**Tech stack** Python 3.11+, PySide6 Essentials, pywinstyles, PyYAML, Pillow, pytest.

**Spec** `docs/superpowers/specs/2026-12-08-visual-detection-toolkit-design.md`

## Global constraints

- Windows 11 and a Chinese Fluent-style interface, with system window controls and the pywinstyles package for Mica.
- Local YOLO Detection boxes. Import reads only, including when reading a YAML file.
- Paths in sample keys use POSIX separators. Label operations verify file content before modifying it. Grouped splitting keeps each group in one output.
- The project begins in an empty, dedicated directory without Git history. Work stays in this directory.

## Tasks

### 1. Dataset import and quality model

**Files** `boxlens/data.py` and `tests/test_data.py`.

- [ ] Write fixture-based failing tests for nested paths, mixed empty/missing/invalid labels, EXIF orientation, collisions, orphan labels, and optional byte-identical duplicates.
- [ ] Implement `Box`, `Issue`, `Sample`, and `Dataset`. Expose `scan_dataset(source, *, image_root=None, label_root=None, classes_file=None, negatives=None, find_duplicates=False, progress=None, cancelled=None)` and `encode_boxes(boxes, class_count)`. Sample keys are relative to the image root or the YAML project layout.
- [ ] Run `python -m pytest tests/test_data.py -q` and verify scan input files remain readable with their original bytes.

### 2. Split, staged export, and group CSV

**Files** `boxlens/split.py` and `tests/test_split.py`.

- [ ] Test stable assignment for the same seed, exact quotas when feasible, rejection of too few groups, group exclusivity, unreviewed negative filtering, and import of the written export.
- [ ] Implement `Assignment(sample, split, group="")`, `SplitPlan(entries, excluded, missing_groups)`, `load_groups(path)`, and `plan_split(dataset, ratios=(80, 10, 10), seed=42, groups=None, include_unreviewed=True)`.
- [ ] Implement `export_dataset(dataset, entries, destination, *, classes=None, overrides=None, manifest=True, progress=None, cancelled=None)`. Validate input fingerprints and path collisions, write a staged directory on the target volume, and publish the checked directory. Batch copies may use overrides for modified labels.
- [ ] Run `python -m pytest tests/test_split.py -q`.

### 3. Edit planning, batch actions, and recovery

**Files** `boxlens/operations.py` and `tests/test_operations.py`.

- [ ] Test edit and batch previews as read-only, drop-last and delete-file behavior, stale files, restoration conflicts, and class table consistency in a copy.
- [ ] Implement `plan_edit(dataset, sample, boxes, *, resolve_invalid=False)` and `plan_batch(dataset, action, *, keys=None, source=None, target=None, name="", order=None, progress=None, cancelled=None)`. Edit plans carry before and after bytes, counts, affected sample keys, skipped items, and the resulting classes.
- [ ] Implement `write_in_place(plan, state_dir, *, progress=None, cancelled=None)`, `export_batch(dataset, plan, destination, *, progress=None, cancelled=None)`, `history(state_dir)`, and `restore_operation(state_dir, operation_id, *, progress=None, cancelled=None)`. Backups and entries are persisted per operation and checked again before restoration.
- [ ] Run `python -m pytest tests/test_operations.py -q`.

### 4. Annotation, main window, and release

**Files** `boxlens/ui/`, `boxlens/__main__.py`, `pyproject.toml`, `README.md`, and focused Qt workflow tests.

- [ ] Exercise English and Chinese path import, navigation, candidate confirmation, editing, filtering, and export through Qt widget handlers with a temporary dataset.
- [ ] Build the main window and annotation editor. Connect QA and batch views to the same dataset, show read-only previews, and refresh the index after writes. Use a Qt worker and support cancelling long jobs.
- [ ] Run the full test suite, start the UI on Windows, and check that the release folder starts through BoxLens.exe. Capture light and dark window states for visual inspection.
