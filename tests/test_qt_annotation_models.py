from PIL import Image
from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QFileDialog
import pytest

from boxlens.inference import ImagePrediction, Prediction, PredictionSet
from boxlens.ui import ai
from conftest import wait_for
from test_github import DATA, REPO, asset, network, release


@pytest.fixture
def dataset(window, tmp_path):
    root = tmp_path / "dataset"
    (root / "images").mkdir(parents=True)
    (root / "labels").mkdir()
    (root / "classes.txt").write_text("part\nbolt\n", encoding="utf-8")
    for name in ("part.png", "shaft.png"):
        Image.new("RGB", (200, 100), "white").save(root / "images" / name)
    window.open_path(root)
    wait_for(lambda: not window.busy)
    assert window.dataset is not None
    return window.dataset


def test_qt_canvas_drawing_saves_normalized_coordinates(window, dataset):
    window.show_page("annotation")
    page = window.annotation
    canvas = page.canvas
    page.draw_class.setCurrentIndex(1)
    page.draw_button.click()
    QApplication.processEvents()

    left = Qt.MouseButton.LeftButton
    origin = canvas.mapFromScene(50, 25)
    corner = canvas.mapFromScene(150, 75)
    QTest.mousePress(canvas.viewport(), left, pos=origin)
    QTest.mouseMove(canvas.viewport(), corner)
    QTest.mouseRelease(canvas.viewport(), left, pos=corner)

    box, = page.boxes
    assert box.class_id == 1
    assert (box.cx, box.cy, box.width, box.height) == pytest.approx((.5, .5, .5, .5), abs=.01)
    assert page.dirty
    assert page.save_state.isVisible() and page.unsaved_label.isVisible()
    page.save_button.click()
    wait_for(lambda: not window.busy)
    values = dataset.samples[0].label_path.read_text().split()
    assert values[0] == "1"
    assert list(map(float, values[1:])) == pytest.approx((.5, .5, .5, .5), abs=.01)
    assert not page.dirty
    assert page.saved_label.isVisible() and not page.unsaved_label.isVisible()


def test_annotation_workspace_hides_floating_docks_while_away(window, dataset):
    window.show_page("annotation")
    page = window.annotation
    dock = page.property_dock
    dock.setFloating(True)
    wait_for(lambda: dock.isWindow() and dock.isVisible())

    window.show_page("overview")
    wait_for(lambda: not dock.isVisible())
    window.show_page("annotation")
    wait_for(dock.isVisible)
    page.reset_layout()
    assert dock.isVisible() and dock.window() is window


def test_canvas_minimap_pans_at_zoom_and_stays_clear_while_drawing(window, dataset):
    window.show_page("annotation")
    page = window.annotation
    canvas = page.canvas
    minimap = canvas.minimap
    assert not minimap.isVisible()
    canvas.fit_active = False
    canvas.scale(4, 4)
    wait_for(minimap.isVisible)

    before = tuple(page.boxes)
    mouse = Qt.MouseButton.LeftButton
    QTest.mousePress(minimap, mouse, pos=QPoint(9, 44))
    leading = canvas.horizontalScrollBar().value()
    QTest.mouseMove(minimap, QPoint(minimap.width() - 9, 44))
    QTest.mouseRelease(minimap, mouse, pos=QPoint(minimap.width() - 9, 44))
    assert canvas.horizontalScrollBar().value() > leading
    assert tuple(page.boxes) == before and not page.dirty

    page.draw_button.click()
    assert not minimap.isVisible()
    page.draw_button.click()
    assert minimap.isVisible()
    canvas.fit()
    assert not minimap.isVisible()


def test_ai_review_filters_images_and_omits_rejected_candidate(window, dataset, tmp_path, monkeypatch):
    first = Prediction(0, .9, .25, .25, .2, .2)
    second = Prediction(1, .8, .65, .65, .2, .2)
    result = PredictionSet(dataset.classes, (
        ImagePrediction(dataset.samples[0], (first,)),
        ImagePrediction(dataset.samples[1], (first, second)),
    ), (("broken.png", "Unable to read image"),))
    previews = []
    monkeypatch.setattr(ai, "predict_dataset", lambda *args, **kwargs: result)
    monkeypatch.setattr(window, "show_ai_preview", previews.append)
    window.show_page("ai")
    page = window.pages["ai"]
    page.set_model(tmp_path / "model.onnx")
    page.predict_button.click()
    wait_for(lambda: page.result is result)

    page.search.setText("shaft")
    assert page.current_item.sample.key == "shaft.png"
    page.skipped_button.click()
    assert page.review_stack.currentWidget() is page.skipped_view
    assert page.skipped_model.rows == [("broken.png", "Unable to read image")]
    page.skipped_button.click()
    assert page.review_stack.currentWidget() is page.workspace
    page.candidate_table.item(0, 0).setCheckState(Qt.CheckState.Unchecked)
    assert page.canvas.candidates == (second,)
    page.one.setChecked(True)
    page.preview_button.click()
    wait_for(lambda: bool(previews))
    change, = previews[0].changes
    assert change.sample.key == "shaft.png"
    assert change.after == b"1 0.65 0.65 0.2 0.2\n"


def test_qt_model_catalog_routes_verified_downloads_and_rejects_changed_files(window, tmp_path, monkeypatch):
    releases = [release("v1", [asset(), asset("lens.onnx", id=45)])]
    network(monkeypatch, releases, DATA, DATA, releases)
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *args: str(tmp_path))
    used, errors = [], []
    monkeypatch.setattr(window, "use_model", lambda path, purpose: used.append((path, purpose)))
    monkeypatch.setattr(window, "report_error", errors.append)
    window.settings["model_repository"] = REPO
    window.show_page("models")
    page = window.pages["models"]
    page.fetch_button.click()
    wait_for(lambda: not window.busy)
    assert not errors
    assert [item.name for item in page.assets] == ["模型.pt", "lens.onnx"]

    page.download_button.click()
    wait_for(lambda: not window.busy)
    pt = tmp_path / "模型.pt"
    assert pt.read_bytes() == DATA
    assert page.recognition_button.isEnabled() and page.training_button.isEnabled()
    page.recognition_button.click()
    assert used == [(pt, "recognition")]

    page.view.selectRow(1)
    page.download_button.click()
    wait_for(lambda: not window.busy)
    assert not page.recognition_button.isEnabled() and not page.training_button.isEnabled()
    assert page.evaluation_button.isEnabled()
    page.evaluation_button.click()
    assert used[-1] == (tmp_path / "lens.onnx", "evaluation")

    page.fetch_button.click()
    wait_for(lambda: not window.busy)
    page.ai_button.click()
    assert used[-1] == (pt, "ai")
    pt.write_bytes(DATA + b"changed")
    page.ai_button.click()
    assert len(used) == 3 and len(errors) == 1
    assert not page.ai_button.isEnabled()
