from dataclasses import replace
import os
from pathlib import Path
import sys

import pytest
import yaml
from PIL import Image

from boxlens.data import Cancelled, scan_dataset
from boxlens.training import TrainingOptions, find_training_yaml, prepare_training, train_detector


def local_data(tmp_path):
    root = tmp_path / "工件 数据"
    for split in ("train", "val"):
        images, labels = root / "images" / split, root / "labels" / split
        images.mkdir(parents=True)
        labels.mkdir(parents=True)
        for i in range(2):
            Image.new("RGB", (96, 96), "red" if i else "blue").save(images / f"{i}.png")
            (labels / f"{i}.txt").write_text("0 0.5 0.5 0.5 0.5\n", encoding="utf-8")
    config = tmp_path / "data.yaml"
    config.write_text("path: 工件 数据\ntrain: images/train\nval: images/val\nnames: [工件]\n", encoding="utf-8")
    weights = tmp_path / "local.pt"
    weights.touch()
    output = tmp_path / "训练 输出"
    output.mkdir()
    return TrainingOptions(config, weights, output, device="cpu", epochs=1, imgsz=64, batch=2)


def test_resolves_relative_split_paths_and_ignores_yaml_extras(tmp_path):
    options = local_data(tmp_path)
    root = tmp_path / "工件 数据"
    lists = root / "lists"
    lists.mkdir()
    (lists / "train.txt").write_text("../images/train/0.png\n./../images/train/1.png\n", encoding="utf-8")
    options.data.write_text(
        "path: 工件 数据\ntrain: [lists/train.txt]\nvalidation: images/val\n"
        "names: {0: 工件}\ndownload: never run this\n",
        encoding="utf-8",
    )
    run = tmp_path / "run"
    run.mkdir()

    normalized = prepare_training(options, run)
    config = yaml.safe_load(normalized.read_text(encoding="utf-8"))

    assert set(config) == {"path", "train", "val", "names"}
    assert Path(config["val"]) == root / "images/val"
    assert config["names"] == ["工件"]
    train_list = Path(config["train"][0])
    assert train_list.parent == run
    assert [Path(line) for line in train_list.read_text(encoding="utf-8").splitlines()] == [
        root / "images/train/0.png", root / "images/train/1.png",
    ]


@pytest.mark.parametrize("field,value", [("batch", 0), ("device", "0,1"), ("lrf", 1.01),
                                        ("mosaic", -0.1), ("lr0", float("nan")), ("workers", -1)])
def test_rejects_out_of_range_training_parameters(tmp_path, field, value):
    options = replace(local_data(tmp_path), **{field: value})
    with pytest.raises(ValueError, match=field):
        prepare_training(options, tmp_path)


@pytest.mark.parametrize("location", ["https://example.invalid/train", "missing", "//server/share/images"])
def test_rejects_unavailable_and_network_dataset_paths(tmp_path, location):
    options = local_data(tmp_path)
    options.data.write_text(
        f"path: 工件 数据\ntrain: {location}\nval: images/val\nnames: [part]\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="train"):
        prepare_training(options, tmp_path)


def test_uses_yaml_from_imported_dataset(tmp_path):
    options = local_data(tmp_path)
    assert find_training_yaml(scan_dataset(options.data)) == options.data
    assert find_training_yaml(scan_dataset(options.data.parent)) == options.data


def test_cancel_stops_an_isolated_worker(tmp_path, monkeypatch):
    options = local_data(tmp_path)
    import boxlens.training as training

    monkeypatch.setattr(training, "_worker_command", lambda _: [
        sys.executable, "-c", "import time; time.sleep(60)",
    ])
    monkeypatch.setattr(training, "_CANCEL_GRACE", 0.05)
    updates = []

    with pytest.raises(Cancelled):
        train_detector(options, progress=lambda *event: updates.append(event), cancelled=lambda: bool(updates))

    assert len(list(options.output.glob("train-*"))) == 1


def test_training_page_uses_checkpoint_trust_and_advances_progress(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication
    import boxlens.ui.training as gui
    from boxlens.training import TrainingResult

    app = QApplication.instance() or QApplication([])
    events = []

    class Host:
        busy = False

        def confirm_checkpoint(self, path):
            events.append(("trust", path))
            return True

        def start_job(self, title, work, callback, *, notify=False, blocking=True):
            events.append(("job", title, notify, blocking))
            callback(work(lambda *_: None, lambda: False))
            return True

        def notice(self, message):
            events.append(("notice", message))

        def report_error(self, message):
            pytest.fail(message)

    options = local_data(tmp_path)
    best = options.output / "best.pt"
    best.touch()

    def fake_run(selected, *, progress, cancelled):
        assert selected.data == options.data
        assert selected.weights == options.weights
        progress(1, selected.epochs, "mAP50 0.50")
        app.processEvents()
        return TrainingResult(options.output, 1, best, None, None)

    monkeypatch.setattr(gui, "train_detector", fake_run)
    page = gui.TrainingPage(Host())
    page.set_dataset(scan_dataset(options.data))
    page.set_weights(options.weights)
    page.output_path.setText(str(options.output))
    page.run_button.click()
    app.processEvents()

    assert [event[0] for event in events] == ["trust", "job", "notice"]
    assert events[1][2:] == (True, False)
    assert page.open_output.isEnabled()
    assert page.progress.value() == 1
    assert page.epoch_counter.text() == "1 / 100"
    assert "mAP50 0.50" in page.activity.toPlainText()
    assert page.run_button.isEnabled()
    page.host.busy = True
    page.run_button.click()
    assert [event[0] for event in events] == ["trust", "job", "notice", "notice"]


@pytest.mark.skipif(os.environ.get("BOXLENS_REAL_TRAINING") != "1", reason="Opt-in CPU training integration test")
def test_real_cpu_training_writes_checkpoint_and_results(tmp_path, monkeypatch):
    monkeypatch.setenv("YOLO_OFFLINE", "true")
    monkeypatch.setenv("YOLO_AUTOINSTALL", "false")
    monkeypatch.setenv("YOLO_CONFIG_DIR", str(tmp_path / "yolo-settings"))
    ultralytics = pytest.importorskip("ultralytics")
    options = local_data(tmp_path)
    ultralytics.YOLO("yolov8n.yaml").save(str(options.weights))
    if worker := os.environ.get("BOXLENS_TEST_WORKER_EXE"):
        import boxlens.training as training

        executable = Path(worker).resolve(strict=True)
        monkeypatch.setattr(training, "_worker_command", lambda request: [
            str(executable), "--training-worker", str(request),
        ])
    events = []

    result = train_detector(options, progress=lambda *event: events.append(event))

    assert result.epochs_completed == 1
    assert result.best.is_file()
    assert result.last.is_file()
    assert result.metrics.is_file()
    log = (result.directory / "training.log").read_text(encoding="utf-8")
    assert "Downloading" not in log
    if (Path(os.environ.get("SystemRoot", "/")) / "Fonts/msyh.ttc").is_file():
        assert "missing from font" not in log
    assert any(done == 1 and total == 1 and "mAP50" in message for done, total, message in events)
