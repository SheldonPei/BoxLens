import csv
import stat
from pathlib import Path

import pytest
from PIL import Image

from boxlens.data import scan_dataset


def dataset_at(root: Path, count: int):
    (root / "images").mkdir(parents=True)
    (root / "labels").mkdir()
    (root / "classes.txt").write_text("零件\n", encoding="utf-8")
    for number in range(count):
        Image.new("RGB", (32, 24), (number, 30, 60)).save(root / "images" / f"{number}.png")
        (root / "labels" / f"{number}.txt").write_text("0 0.5 0.5 0.5 0.5\n", encoding="utf-8")
    return scan_dataset(root)


def test_stratified_split_preserves_quotas_and_covers_rare_class(tmp_path):
    from boxlens.split import plan_split

    root = tmp_path / "dataset"
    dataset_at(root, 15)
    (root / "classes.txt").write_text("common\nrare\n", encoding="utf-8")
    for index in (0, 1, 2):
        with (root / "labels" / f"{index}.txt").open("a", encoding="utf-8") as stream:
            stream.write("1 .3 .3 .2 .2\n")
    dataset = scan_dataset(root)
    split = plan_split(dataset, (60, 20, 20), stratify=True)
    assert [sum(entry.split == name for entry in split.entries) for name in ("train", "val", "test")] == [9, 3, 3]
    assert {entry.split for entry in split.entries if any(box.class_id == 1 for box in entry.sample.boxes)} == {
        "train", "val", "test"
    }


def test_dataset_creation_keeps_same_stem_images_separately_labelable(tmp_path):
    from boxlens.split import create_dataset

    inputs = [tmp_path / "part.png", tmp_path / "part.jpg"]
    for image in inputs:
        Image.new("RGB", (40, 32), "navy").save(image)
    root = create_dataset(inputs, ("零件",), tmp_path / "dataset")
    result = scan_dataset(root)
    assert result.classes == ("零件",)
    assert len({sample.label_path for sample in result.samples}) == 2
    assert all(sample.label_state == "missing" for sample in result.samples)


def test_near_duplicates_detect_resized_cross_split_images(tmp_path):
    from PIL import ImageDraw
    from boxlens.split import Assignment, find_split_duplicates

    root = tmp_path / "dataset"
    dataset_at(root, 3)
    with Image.new("RGB", (120, 80), "#cbe9db") as image:
        ImageDraw.Draw(image).ellipse((20, 15, 45, 67), fill="navy")
        image.save(root / "images" / "0.png")
        image.resize((240, 160)).save(root / "images" / "1.png")
    source = scan_dataset(root)
    entries = tuple(Assignment(sample, split) for sample, split in zip(source.samples, ("train", "val", "test")))
    pairs, skipped, truncated = find_split_duplicates(entries)
    assert [(left.sample.key, right.sample.key) for left, right, _ in pairs] == [("0.png", "1.png")]
    assert not skipped and not truncated


def test_seeded_split_uses_exact_quotas_and_exports_reloadable_manifest(tmp_path):
    from boxlens.split import export_dataset, plan_split

    dataset = dataset_at(tmp_path / "导入", 10)
    plan = plan_split(dataset)
    assert plan.entries == plan_split(dataset).entries
    assert [sum(entry.split == key for entry in plan.entries) for key in ("train", "val", "test")] == [8, 1, 1]
    assert [entry.sample.key for entry in plan.entries] != [
        entry.sample.key for entry in plan_split(dataset, seed=7).entries
    ]
    result = export_dataset(dataset, plan.entries, tmp_path / "导出")
    reloaded = scan_dataset(result / "data.yaml")
    assert len(reloaded.samples) == 10
    assert reloaded.classes == ("零件",)
    with (result / "split_manifest.csv").open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert len({row["output"] for row in rows}) == 10
    assert all((result / row["output"]).is_file() for row in rows)


def test_grouping_keeps_each_video_in_one_subset(tmp_path):
    from boxlens.split import load_groups, plan_split

    dataset = dataset_at(tmp_path / "project", 8)
    file = tmp_path / "groups.csv"
    file.write_text("path,group\n0.png,vid1\n1.png,vid1\n2.png,vid2\n3.png,vid2\n", encoding="utf-8-sig")
    plan = plan_split(dataset, (75, 25, 0), groups=load_groups(file))
    for name in ("vid1", "vid2"):
        assert len({entry.split for entry in plan.entries if entry.group == name}) == 1
    assert plan.missing_groups == 4
    assert {entry.split for entry in plan.entries} == {"train", "val"}
    with pytest.raises(ValueError):
        plan_split(dataset, groups={sample.key: "one-video" for sample in dataset.samples})


def test_unreviewed_no_boxes_can_be_excluded(tmp_path):
    from boxlens.split import plan_split

    dataset_at(tmp_path / "project", 5)
    root = tmp_path / "project"
    (root / "labels" / "0.txt").write_text("", encoding="utf-8")
    (root / "labels" / "1.txt").unlink()
    scanned = scan_dataset(root)
    marked = scan_dataset(root, negatives={"1.png": scanned.samples[1].image_signature})
    plan = plan_split(marked, (80, 20, 0), include_unreviewed=False)
    assert {entry.sample.key for entry in plan.entries} == {"1.png", "2.png", "3.png", "4.png"}
    assert plan.excluded[0][0] == "0.png"


def test_export_refuses_stale_labels_and_cleans_up_staging(tmp_path):
    from boxlens.split import export_dataset, plan_split

    dataset = dataset_at(tmp_path / "project", 4)
    plan = plan_split(dataset, (80, 20, 0))
    (tmp_path / "project" / "labels" / "0.txt").write_text("0 0.4 0.5 0.5 0.5\n", encoding="utf-8")
    target = tmp_path / "out"
    with pytest.raises(ValueError, match="发生变化"):
        export_dataset(dataset, plan.entries, target)
    assert not target.exists()
    assert not list(tmp_path.glob(".boxlens-*"))


def test_read_only_annotation_can_be_copied_in_a_new_split(tmp_path):
    root = tmp_path / "project"
    dataset_at(root, 3)
    original = root / "labels" / "0.txt"
    original.chmod(stat.S_IREAD)
    try:
        from boxlens.split import export_dataset, plan_split

        dataset = scan_dataset(root)
        plan = plan_split(dataset)
        result = export_dataset(dataset, plan.entries, tmp_path / "out")
        assert len(plan.entries) == 3
        copy = next((result / "labels").rglob("0.txt"))
        assert original.read_bytes() == copy.read_bytes()
    finally:
        original.chmod(stat.S_IREAD | stat.S_IWRITE)


def test_similarity_methods_find_duplicates_with_algorithm_specific_metrics(tmp_path):
    from boxlens.split import find_similar_images

    root = tmp_path / "dataset"
    dataset_at(root, 3)
    source = scan_dataset(root)
    pairs, skipped, truncated = find_similar_images((source.samples[0], source.samples[0]), method="exact")
    assert len(pairs) == 1 and pairs[0][2] == pytest.approx(100)
    assert not skipped and not truncated
    for method, threshold in (("phash", 0), ("ssim", 99), ("histogram", 99)):
        pairs, skipped, truncated = find_similar_images((source.samples[0], source.samples[0]),
                                                        method=method, threshold=threshold)
        assert len(pairs) == 1
        assert pairs[0][2] == pytest.approx(0 if method == "phash" else 100)
        assert not skipped and not truncated


def test_similarity_threshold_validation_and_cancellation(tmp_path):
    from boxlens.data import Cancelled
    from boxlens.split import find_similar_images

    with pytest.raises(ValueError):
        find_similar_images((), method="phash", threshold=65)
    with pytest.raises(ValueError):
        find_similar_images((), method="unknown")
    source = dataset_at(tmp_path / "dataset", 1)
    with pytest.raises(Cancelled):
        find_similar_images(source.samples, cancelled=lambda: True)
