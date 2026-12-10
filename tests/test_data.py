import stat
from pathlib import Path

import pytest
from PIL import Image

from boxlens.data import Box, Cancelled, encode_boxes, file_digest, scan_dataset, validate_box


def save_image(path: Path, *, orientation: int | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with Image.new("RGB", (10, 6), "green") as image:
        if orientation is None:
            image.save(path)
        else:
            exif = Image.Exif()
            exif[274] = orientation
            image.save(path, exif=exif)


def put(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def test_scan_pairs_nested_paths_and_keeps_valid_rows(tmp_path):
    image = tmp_path / "images/train/工件/0003.jpg"
    label = tmp_path / "labels/train/工件/0003.txt"
    save_image(image, orientation=6)
    put(tmp_path / "classes.txt", "\ufeff猫\r\n狗\r\n".encode())
    original_label = (
        b"\xef\xbb\xbf 0 0.5 0.5 0.6 0.2\r\n"
        b"\r\nwrong line\r\n3 0.5 0.5 0.5 0.5\r\n0 0.5 0.5 nan 0.5\r\n"
        b"0 0.5 0.5 0.6 0.2\r\n1 0.2 0.5 0.4 1\r\n"
    )
    put(label, original_label)
    originals = {path: path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()}

    dataset = scan_dataset(tmp_path)

    assert dataset.classes == ("猫", "狗")
    sample, = dataset.samples
    assert sample.key == "train/工件/0003.jpg"
    assert sample.split == "train"
    assert sample.label_path == label
    assert sample.image_size == (6, 10)
    assert sample.label_state == "invalid"
    assert sample.boxes == (Box(0, 0.5, 0.5, 0.6, 0.2), Box(1, 0.2, 0.5, 0.4, 1))
    assert sample.label_digest == file_digest(label)
    assert [(issue.code, issue.line) for issue in sample.issues] == [
        ("invalid_row", 3),
        ("invalid_class", 4),
        ("invalid_coordinates", 5),
        ("duplicate_box", 6),
    ]
    assert {path: path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()} == originals


def test_missing_and_empty_labels_require_current_readable_negative_confirmation(tmp_path):
    put(tmp_path / "classes.txt", b"part\n")
    save_image(tmp_path / "images/empty.png")
    save_image(tmp_path / "images/missing.bmp")
    put(tmp_path / "images/broken.png", b"not an image")
    put(tmp_path / "labels/empty.txt", b" \n\t\r\n")
    first = scan_dataset(tmp_path)
    prior = {sample.key: sample.image_signature for sample in first.samples}

    save_image(tmp_path / "images/missing.bmp", orientation=None)
    with (tmp_path / "images/missing.bmp").open("ab") as stream:
        stream.write(b"changed image")
    sample_by_key = {sample.key: sample for sample in scan_dataset(tmp_path, negatives=prior).samples}

    assert sample_by_key["empty.png"].label_state == "empty"
    assert sample_by_key["empty.png"].negative
    assert sample_by_key["missing.bmp"].label_state == "missing"
    assert not sample_by_key["missing.bmp"].negative
    assert any(issue.code == "missing_label" for issue in sample_by_key["missing.bmp"].issues)
    assert not sample_by_key["broken.png"].negative
    assert sample_by_key["broken.png"].image_size is None
    assert any(issue.code == "broken_image" for issue in sample_by_key["broken.png"].issues)
    assert not (tmp_path / "labels/missing.txt").exists()


def test_windows_case_insensitive_label_collisions_and_orphans(tmp_path):
    put(tmp_path / "classes.txt", b"part\n")
    save_image(tmp_path / "images/test/Part.JPG")
    save_image(tmp_path / "images/test/part.PNG")
    save_image(tmp_path / "images/test/other.JPG")
    put(tmp_path / "labels/test/pArT.txt", b"0 0.5 0.5 1 1\n")
    put(tmp_path / "labels/test/OTHER.TXT", b"0 0.5 0.5 1 1\n")
    put(tmp_path / "labels/test/unused.txt", b"")

    dataset = scan_dataset(tmp_path)

    other, first, second = dataset.samples
    assert other.label_path.name == "OTHER.TXT"
    assert other.label_state == "valid"
    assert first.label_path == second.label_path == tmp_path / "labels/test/pArT.txt"
    assert first.key != second.key
    assert any(issue.code == "pair_collision" for issue in first.issues)
    assert any(issue.code == "pair_collision" for issue in second.issues)
    assert [issue.path for issue in dataset.issues if issue.code == "orphan_label"] == [
        str(tmp_path / "labels/test/unused.txt")
    ]


def test_rejects_a_directory_or_class_file_as_a_label_target(tmp_path):
    save_image(tmp_path / "images/occupied.png")
    save_image(tmp_path / "images/classes.png")
    (tmp_path / "labels/occupied.txt").mkdir(parents=True)
    classes = tmp_path / "labels/classes.txt"
    put(classes, b"part\n")

    dataset = scan_dataset(tmp_path, classes_file=classes)

    assert all(any(issue.code == "pair_collision" for issue in sample.issues) for sample in dataset.samples)
    assert all(issue.code != "orphan_label" for issue in dataset.issues)
    assert classes.read_bytes() == b"part\n"


def test_read_only_label_is_viewable_but_has_read_only_diagnostic(tmp_path):
    put(tmp_path / "classes.txt", b"part\n")
    save_image(tmp_path / "images/item.png")
    label = tmp_path / "labels/item.txt"
    put(label, b"0 0.5 0.5 1 1")
    label.chmod(stat.S_IREAD)
    try:
        sample, = scan_dataset(tmp_path).samples

        assert sample.label_state == "valid"
        assert sample.boxes == (Box(0, 0.5, 0.5, 1, 1),)
        assert [issue.code for issue in sample.issues] == ["read_only_label"]
    finally:
        label.chmod(stat.S_IREAD | stat.S_IWRITE)


def test_separate_yaml_class_table_uses_names_by_index(tmp_path):
    save_image(tmp_path / "images/item.png")
    classes = tmp_path / "custom.yaml"
    put(classes, b"names:\n  1: seam\n  0: part\n")
    dataset = scan_dataset(tmp_path, image_root=tmp_path / "images", classes_file=classes)
    assert dataset.classes == ("part", "seam")


def test_label_root_occupied_by_a_file_is_a_pair_collision(tmp_path):
    put(tmp_path / "classes.txt", b"part\n")
    save_image(tmp_path / "images/item.png")
    label_root = tmp_path / "annotations"
    put(label_root, b"occupied")

    sample, = scan_dataset(tmp_path, label_root=label_root).samples

    assert any(issue.code == "pair_collision" for issue in sample.issues)
    assert sample.label_state == "invalid"


def test_duplicate_images_are_opt_in_and_use_byte_identity(tmp_path):
    put(tmp_path / "classes.txt", b"part\n")
    save_image(tmp_path / "images/first.png")
    put(tmp_path / "images/second.png", (tmp_path / "images/first.png").read_bytes())
    put(tmp_path / "images/third.png", (tmp_path / "images/first.png").read_bytes() + b"trailer")

    assert not any(issue.code == "duplicate_image" for issue in scan_dataset(tmp_path).issues)
    inspected = scan_dataset(tmp_path, find_duplicates=True)
    assert {
        issue.sample_key for issue in inspected.issues if issue.code == "duplicate_image"
    } == {"first.png", "second.png"}


def test_yaml_supports_local_split_dirs_and_image_lists(tmp_path):
    base = tmp_path / "dataset"
    listed = base / "lists/valid.txt"
    save_image(base / "images/train/part.png")
    save_image(base / "images/quality/valid.jpg")
    save_image(base / "images/quality/unlisted.jpg")
    put(base / "labels/train/part.txt", b"0 0.5 0.5 0.3 0.4")
    put(base / "labels/quality/valid.txt", b"1 0.5 0.5 0.3 0.4")
    put(listed, b"../images/quality/valid.jpg\n")
    config = tmp_path / "dataset.yaml"
    put(config, b"path: dataset\nnames: {1: second, 0: first}\ntrain: images/train\nval: [lists/valid.txt]\n")

    dataset = scan_dataset(config)

    assert dataset.source == config
    assert dataset.root == base
    assert dataset.classes == ("first", "second")
    assert [(sample.key, sample.split, sample.label_state) for sample in dataset.samples] == [
        ("quality/valid.jpg", "val", "valid"),
        ("train/part.png", "train", "valid"),
    ]


def test_opening_a_dataset_directory_detects_its_yaml(tmp_path):
    save_image(tmp_path / "images/train/included.png")
    save_image(tmp_path / "images/unlisted.png")
    put(tmp_path / "data.yaml", b"names: [part]\ntrain: images/train\n")

    dataset = scan_dataset(tmp_path)

    assert dataset.source == tmp_path
    assert dataset.classes == ("part",)
    assert [(sample.key, sample.split) for sample in dataset.samples] == [
        ("train/included.png", "train")
    ]


@pytest.mark.parametrize(
    "content, message",
    [
        (b"names: [part]\ntrain: https://example.invalid/images\n", "https://"),
        (b"names: {1: part}\ntrain: images\n", "names"),
        (b"names: [part]\ndownload: https://example.invalid/images.zip\ntrain: images\n", "images"),
    ],
)
def test_yaml_rejects_invalid_locations_or_names_without_fetching(tmp_path, content, message):
    config = tmp_path / "data.yaml"
    put(config, content)
    with pytest.raises(ValueError, match=message):
        scan_dataset(config)


def test_yaml_rejects_a_nonpath_split_value(tmp_path):
    save_image(tmp_path / "images/item.png")
    config = tmp_path / "data.yaml"
    put(config, b"names: [part]\ntrain: false\n")

    with pytest.raises(ValueError, match="False"):
        scan_dataset(config)


def test_yaml_does_not_follow_directory_links(tmp_path):
    staging = tmp_path / "elsewhere"
    save_image(staging / "item.png")
    config = tmp_path / "project/data.yaml"
    put(config, b"names: [part]\ntrain: linked\n")
    try:
        (config.parent / "linked").symlink_to(staging, target_is_directory=True)
    except OSError as error:
        pytest.skip(f"Directory symlinks are unavailable: {error}")

    with pytest.raises(ValueError, match="linked"):
        scan_dataset(config)


def test_label_root_link_is_a_pair_collision_and_is_not_read(tmp_path):
    project = tmp_path / "project"
    outside = tmp_path / "other"
    put(project / "classes.txt", b"part\n")
    put(outside / "item.txt", b"0 0.5 0.5 1 1")
    put(outside / "unpaired.txt", b"")
    save_image(project / "images/item.png")
    try:
        (project / "labels").symlink_to(outside, target_is_directory=True)
    except OSError as error:
        pytest.skip(f"Directory symlinks are unavailable: {error}")

    dataset = scan_dataset(project)

    sample, = dataset.samples
    assert sample.boxes == ()
    assert [issue.code for issue in dataset.issues] == ["pair_collision"]


def test_explicit_separate_roots_and_case_preserving_key(tmp_path):
    source = tmp_path / "project"
    source.mkdir()
    images, labels = tmp_path / "Photos", tmp_path / "Annotations"
    classes = tmp_path / "my_classes.txt"
    save_image(images / "val/Line/One.png")
    put(labels / "val/Line/One.txt", b"0 0.5 0.5 1 1")
    put(classes, b"part\n")

    sample, = scan_dataset(source, image_root=images, label_root=labels, classes_file=classes).samples

    assert sample.key == "val/Line/One.png"
    assert sample.split == "val"
    assert sample.label_path == labels / "val/Line/One.txt"
    assert sample.label_state == "valid"


def test_split_first_layout_keeps_split_and_pairs_with_sibling_labels(tmp_path):
    put(tmp_path / "classes.txt", b"part\n")
    save_image(tmp_path / "train/images/line/one.png")
    put(tmp_path / "train/labels/line/one.txt", b"0 0.5 0.5 1 1")
    save_image(tmp_path / "val/images/line/one.png")
    put(tmp_path / "val/labels/line/one.txt", b"0 0.5 0.5 1 1")

    dataset = scan_dataset(tmp_path)

    assert [(sample.key, sample.split, sample.label_state) for sample in dataset.samples] == [
        ("train/images/line/one.png", "train", "valid"),
        ("val/images/line/one.png", "val", "valid"),
    ]


def test_yaml_root_at_images_directory_pairs_with_sibling_label_root(tmp_path):
    save_image(tmp_path / "images/train/labeled.png")
    put(tmp_path / "labels/train/labeled.txt", b"0 0.5 0.5 0.4 0.3\n")
    save_image(tmp_path / "images/test/negative.png")
    put(tmp_path / "labels/test/negative.txt", b"")
    put(tmp_path / "data.yaml", b"path: ./images\nnames: [part]\ntrain: train\ntest: test\n")

    dataset = scan_dataset(tmp_path / "data.yaml")

    assert dataset.root == tmp_path
    assert [(sample.key, sample.label_state, len(sample.boxes)) for sample in dataset.samples] == [
        ("test/negative.png", "empty", 0), ("train/labeled.png", "valid", 1),
    ]
    assert dataset.samples[0].label_path == tmp_path / "labels/test/negative.txt"
    assert dataset.samples[1].label_path == tmp_path / "labels/train/labeled.txt"


def test_fast_desktop_scan_reads_image_headers_without_decoding_pixels(tmp_path, monkeypatch):
    save_image(tmp_path / "images/rotated.png", orientation=6)
    put(tmp_path / "classes.txt", b"part\n")

    def reject_png_exif_decode(_image):
        pytest.fail("Reading PNG EXIF decoded the complete image")

    monkeypatch.setattr("PIL.PngImagePlugin.PngImageFile.getexif", reject_png_exif_decode)

    sample, = scan_dataset(tmp_path, verify_images=False).samples

    assert sample.image_size == (6, 10)
    assert sample.label_state == "missing"
    assert not any(issue.code == "broken_image" for issue in sample.issues)


def test_six_decimal_rounding_clips_a_box_to_the_image_boundary(tmp_path):
    save_image(tmp_path / "images/item.png")
    put(tmp_path / "classes.txt", b"part\n")
    label = tmp_path / "labels/item.txt"
    row = b"0 0.655079 0.054545 0.158185 0.109091\n"
    put(label, row)

    sample, = scan_dataset(tmp_path).samples

    assert sample.label_state == "valid"
    box, = sample.boxes
    assert box.cy - box.height / 2 == pytest.approx(0)
    assert box.cy + box.height / 2 == pytest.approx(.1090905)
    assert label.read_bytes() == row


def test_invalid_utf8_line_keeps_readable_boxes_and_original_digest(tmp_path):
    put(tmp_path / "classes.txt", b"part\n")
    save_image(tmp_path / "images/item.png")
    label = tmp_path / "labels/item.txt"
    put(label, b"\xff\r\n0 0.5 0.5 1 1\r\n")

    sample, = scan_dataset(tmp_path).samples

    assert sample.label_state == "invalid"
    assert sample.boxes == (Box(0, 0.5, 0.5, 1, 1),)
    assert sample.label_digest == file_digest(label)
    assert [(issue.code, issue.line) for issue in sample.issues] == [("invalid_encoding", 1)]


def test_serialization_validates_and_preserves_float_precision():
    assert encode_boxes([], 0) == b""
    box = Box(0, 0.5, 0.5, 0.00000000003, 1)
    serialized = encode_boxes([box], 1)
    class_id, *coordinates = serialized.decode("ascii").split()
    assert class_id == "0"
    assert tuple(map(float, coordinates)) == (box.cx, box.cy, box.width, box.height)
    assert validate_box(box, 1) is None
    assert validate_box(Box(0, 0.05, 0.5, 0.4, 0.4), 1)
    assert validate_box(Box(0, 0, 0.5, 1e-17, 0.4), 1)
    with pytest.raises(ValueError):
        encode_boxes([Box(1, 0.5, 0.5, 0.4, 0.4)], 1)
    with pytest.raises(ValueError):
        encode_boxes([box, box], 1)


def test_scan_progress_can_cancel_before_the_next_image(tmp_path):
    put(tmp_path / "classes.txt", b"part\n")
    save_image(tmp_path / "images/first.jpg")
    save_image(tmp_path / "images/second.png")
    events = []

    with pytest.raises(Cancelled):
        scan_dataset(
            tmp_path,
            progress=lambda done, total, message: events.append((done, total, message)),
            cancelled=lambda: any(done == 1 for done, _, _ in events),
        )

    assert [(done, total) for done, total, _ in events] == [(0, 2), (1, 2)]
