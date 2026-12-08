import time
from pathlib import Path

import pytest
from PIL import Image
from PySide6.QtCore import QPointF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def until(app, finished, timeout=10):
    start = time.monotonic()
    while not finished():
        app.processEvents()
        QTest.qWait(10)
        if time.monotonic() - start > timeout:
            pytest.fail("Qt workflow did not finish")


def test_open_draw_and_save_label_through_main_window(app, tmp_path: Path, monkeypatch):
    from boxlens.ui.window import MainWindow

    root = tmp_path / "相机样本"
    (root / "images").mkdir(parents=True)
    (root / "labels").mkdir()
    (root / "classes.txt").write_text("包装盒\n", encoding="utf-8")
    Image.new("RGB", (320, 240), "white").save(root / "images" / "第一张.jpg")
    Image.new("RGB", (320, 240), "white").save(root / "images" / "第二张.jpg")
    window = MainWindow(state_root=tmp_path / "state", native_effects=False)
    window.show()
    try:
        window.open_path(root)
        until(app, lambda: window.dataset is not None and not window.busy)
        window.show_page("annotation")
        annotation = window.annotation
        until(app, lambda: annotation.current_sample is not None and annotation.canvas.has_image)
        annotation.draw_button.click()
        canvas = annotation.canvas
        start = canvas.mapFromScene(QPointF(80, 60))
        end = canvas.mapFromScene(QPointF(240, 180))
        QTest.mousePress(canvas.viewport(), Qt.MouseButton.LeftButton, pos=start)
        QTest.mouseMove(canvas.viewport(), end)
        QTest.mouseRelease(canvas.viewport(), Qt.MouseButton.LeftButton, pos=end)
        assert annotation.dirty
        assert not (root / "labels" / "第一张.txt").exists()
        original_image_open = Image.open
        opened = []

        def track_image(path, *args, **kwargs):
            opened.append(Path(path).name)
            return original_image_open(path, *args, **kwargs)

        monkeypatch.setattr(Image, "open", track_image)
        annotation.save_button.click()
        until(app, lambda: not window.busy and not annotation.dirty)
        fields = (root / "labels" / "第一张.txt").read_text(encoding="utf-8").split()
        assert fields[0] == "0"
        assert [float(field) for field in fields[1:]] == pytest.approx([.5, .5, .5, .5], abs=.02)
        assert window.dataset.samples[0].label_state == "valid"
        assert "第二张.jpg" not in opened
    finally:
        window.close()


def test_qa_can_focus_annotation_and_confirm_a_negative(app, tmp_path: Path):
    from boxlens.ui.window import MainWindow

    root = tmp_path / "project"
    (root / "images").mkdir(parents=True)
    (root / "labels").mkdir()
    (root / "classes.txt").write_text("part\n", encoding="utf-8")
    config = root / "data.yaml"
    config.write_text("train: images\nnames: [part]\n", encoding="utf-8")
    Image.new("RGB", (32, 24), "white").save(root / "images" / "empty.png")
    window = MainWindow(state_root=tmp_path / "state", native_effects=False)
    window.show()
    try:
        window.open_path(root)
        until(app, lambda: window.dataset is not None and not window.busy)
        issue = window.dataset.issues[0]
        assert issue.code == "missing_label"
        window.show_issue(issue)
        assert window.annotation.current_sample.key == "empty.png"
        window.annotation.negative_button.click()
        until(app, lambda: not window.busy and window.dataset.samples[0].negative)
        assert not (root / "labels" / "empty.txt").exists()
        window.open_path(config)
        until(app, lambda: not window.busy and window.dataset.source == config)
        assert window.dataset.samples[0].negative
    finally:
        window.close()


def test_ai_preview_excludes_unchecked_candidates(app, tmp_path: Path, monkeypatch):
    from boxlens.inference import ImagePrediction, Prediction, PredictionSet
    from boxlens.ui.window import MainWindow

    root = tmp_path / "project"
    (root / "images").mkdir(parents=True)
    (root / "labels").mkdir()
    (root / "classes.txt").write_text("part\n", encoding="utf-8")
    Image.new("RGB", (100, 80), "white").save(root / "images" / "sample.png")
    window = MainWindow(state_root=tmp_path / "state", native_effects=False)
    window.show()
    try:
        window.open_path(root)
        until(app, lambda: window.dataset is not None and not window.busy)
        window.show_page("ai")
        page = window.pages["ai"]
        result = PredictionSet(("part",), (ImagePrediction(window.dataset.samples[0], (
            Prediction(0, .9, .25, .5, .2, .2), Prediction(0, .7, .75, .5, .2, .2),
        )),))
        monkeypatch.setattr("boxlens.ui.ai.predict_dataset", lambda *args, **kwargs: result)
        page.model_file.setText(str(tmp_path / "local.onnx"))
        page.predict_button.click()
        until(app, lambda: page.result is not None and not window.busy)
        page.candidate_table.item(0, 0).setCheckState(Qt.CheckState.Unchecked)
        previews = []
        monkeypatch.setattr(window, "show_prediction_preview", previews.append)
        page.preview_button.click()
        until(app, lambda: bool(previews) and not window.busy)
        assert previews[0].changes[0].after_count == 1
        assert float(previews[0].changes[0].after.decode().split()[1]) == .75
        assert not (root / "labels" / "sample.txt").exists()
    finally:
        window.close()
