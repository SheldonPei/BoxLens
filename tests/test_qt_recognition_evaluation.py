import csv
import subprocess
from threading import Event

from PIL import Image
from PyQt6.QtCore import QEvent, QMimeData, QPoint, QPointF, Qt, QUrl
from PyQt6.QtGui import QDragEnterEvent, QDropEvent, QMouseEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QFileDialog

from boxlens.inference import ImagePrediction, Prediction, PredictionSet
from boxlens.recognition import Detection, ImageResult, LiveFrame
from boxlens.video import FrameExport, VideoResult, ffmpeg_executable

from conftest import wait_for


def _visible_windows():
    return {widget for widget in QApplication.topLevelWidgets() if widget.isVisible()}


def _drop(widget, *urls):
    files = QMimeData()
    files.setUrls(urls)
    copy, click, modifiers = Qt.DropAction.CopyAction, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
    entering = QDragEnterEvent(QPoint(2, 2), copy, files, click, modifiers)
    QApplication.sendEvent(widget, entering)
    if not entering.isAccepted():
        return False
    assert widget.property("dragOver")
    drop = QDropEvent(QPointF(2, 2), copy, files, click, modifiers)
    QApplication.sendEvent(widget, drop)
    assert not widget.property("dragOver")
    return drop.isAccepted()


def test_live_recognition_stop_releases_source_and_keeps_final_frame(window, tmp_path, monkeypatch):
    path = tmp_path / "camera.pt"
    path.touch()
    continue_inference = Event()
    released = Event()
    confirmed = []

    class Model:
        task = "segment"
        names = {0: "工件"}

        def __init__(self, path):
            self.path = path

        def live_frames(self, kind, source, options, stopped, *, preview):
            assert (kind, source, options.mode, options.device) == ("camera", 0, "auto", "cpu")
            try:
                preview(Image.new("RGB", (32, 32), "blue"))
                while not stopped() and not continue_inference.wait(.01):
                    pass
                if not stopped():
                    yield LiveFrame(Image.new("RGB", (32, 32)), 3.0, (), "cpu")
                while not stopped():
                    released.wait(.01)
            finally:
                released.set()

    monkeypatch.setattr("boxlens.ui.recognition.RecognitionModel", Model)
    monkeypatch.setattr(window, "confirm_checkpoint", lambda path: confirmed.append(path) or True)
    window.use_model(path, "recognition")
    page = window.pages["recognition"]
    wait_for(lambda: page.model is not None)
    assert confirmed == [path]
    assert window.active_page == "recognition"
    page.device.setCurrentText("cpu")
    camera = page.source_buttons[2]
    camera.click()
    try:
        wait_for(lambda: page._raw_photo is not None)
        assert page._photo is None
        continue_inference.set()
        wait_for(lambda: page._photo is not None)
    finally:
        page.stop_button.click()
        wait_for(lambda: not window.busy)

    assert released.is_set()
    assert page._photo is not None
    assert page.throughput.values
    assert not page.stop_button.isEnabled()
    assert camera.isEnabled()
    assert window.activity.records[0][:2] == ("识别 · 摄像头", "已取消")


def test_batch_recognition_filters_and_enlarges_in_the_main_window(window, tmp_path, monkeypatch):
    image = tmp_path / "workpiece.png"
    Image.new("RGB", (64, 48), "white").save(image)

    class Model:
        task = "detect"
        names = {0: "工件"}

        def __init__(self, path):
            self.path = path

        def batch_images(self, paths, _options, _stopped):
            assert paths == (image,)
            yield ImageResult(image, Image.new("RGB", (50, 40), "green"),
                              (Detection(0, "工件", .8, (2, 2, 12, 20)),), 5)

    monkeypatch.setattr("boxlens.ui.recognition.RecognitionModel", Model)
    monkeypatch.setattr(window, "confirm_checkpoint", lambda _path: True)
    model = tmp_path / "batch.pt"
    model.touch()
    window.show_page("recognition")
    page = window.pages["recognition"]
    assert not _drop(page.drop_zone, QUrl.fromLocalFile(str(image)))
    assert not _drop(page.drop_zone, QUrl("https://example.test/inference.pt"))
    assert _drop(page.drop_zone, QUrl.fromLocalFile(str(model)))
    wait_for(lambda: page.model is not None)
    assert _drop(page.drop_zone, QUrl.fromLocalFile(str(image)))
    wait_for(lambda: not window.busy)
    gallery = page.gallery
    assert gallery.thumbnails.count() == 1
    gallery.status_filter.setCurrentText("失败")
    assert gallery._content.currentWidget() is gallery._empty_page
    assert gallery.reset_empty.isVisible()
    gallery.reset_empty.click()
    gallery.search.setText("工件")
    wait_for(lambda: not gallery._filter_timer.isActive())
    assert gallery.thumbnails.count() == 1
    gallery.thumbnails.setCurrentRow(0)
    before = _visible_windows()
    gallery.open_preview.click()
    assert gallery._stack.currentWidget() == gallery._viewer_page
    assert gallery._viewer._pixmap is not None
    assert _visible_windows() == before


def _dataset(root, *, split=""):
    image_root = root / "images" / split
    label_root = root / "labels" / split
    image_root.mkdir(parents=True)
    label_root.mkdir(parents=True)
    Image.new("RGB", (96, 64), "white").save(image_root / "scene.png")
    (label_root / "scene.txt").write_text("0 .2 .5 .22 .38\n", encoding="utf-8")
    (root / "classes.txt").write_text("工件\n", encoding="utf-8")


def test_video_drop_copy_and_retry_preserve_other_results(window, tmp_path, monkeypatch):
    import boxlens.ui.video as gui

    sources = tuple(tmp_path / name for name in ("first.mp4", "second.mp4"))
    for path in sources:
        path.touch()
    output = tmp_path / "frames"
    output.mkdir()
    calls = []

    def export(paths, root, _options, *, progress, stopped, update):
        assert root == output and not stopped()
        calls.append(paths)
        results = tuple(VideoResult(path, "failed", error="无法读取") if len(calls) == 1 and path == sources[1]
                        else VideoResult(path, "done", 4, output) for path in paths)
        for video in results:
            update(video)
        progress(len(paths), len(paths), "导出完成")
        return FrameExport(results)

    monkeypatch.setattr(gui, "export_frames", export)
    window.show_page("video")
    page = window.pages["video"]
    assert _drop(page.drop_zone, *(QUrl.fromLocalFile(str(path)) for path in sources))
    wait_for(lambda: len(page.videos) == 2 and not window.busy)
    page.view.selectRow(0)
    page.copy_source.click()
    assert QApplication.clipboard().text() == str(sources[0])
    assert "已复制" in page.copy_source.text()
    page.output.setText(str(output))
    page.start.click()
    wait_for(lambda: page.retry.isEnabled())
    first = page.videos[sources[0]]
    assert page.videos[sources[1]].status == "failed"
    page.retry.click()
    wait_for(lambda: not window.busy)
    assert calls == [sources, sources[1:]]
    assert page.videos[sources[0]] is first
    assert page.videos[sources[1]].status == "done"


def test_video_preview_reads_real_chapters_and_coalesces_seeks(window, tmp_path):
    source = tmp_path / "chaptered.mkv"
    metadata = tmp_path / "chapters.txt"
    metadata.write_text(
        ";FFMETADATA1\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=0\nEND=1500\ntitle=Start\n"
        "[CHAPTER]\nTIMEBASE=1/1000\nSTART=1500\nEND=3000\ntitle=Inspect\n", encoding="utf-8",
    )
    subprocess.run(
        [ffmpeg_executable(), "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=96x64:r=10:d=3",
         "-f", "ffmetadata", "-i", str(metadata), "-map", "0:v", "-map_chapters", "1",
         "-c:v", "ffv1", "-threads", "1", str(source)],
        check=True, timeout=20, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    window.show_page("video")
    page = window.pages["video"]
    assert _drop(page.drop_zone, QUrl.fromLocalFile(str(source)))
    wait_for(lambda: bool(page.videos) and not window.busy)
    page.view.selectRow(0)
    page.preview_button.click()
    preview = page.preview
    wait_for(lambda: not preview.picture.pixmap().isNull())
    assert preview.source == source
    assert preview.slider.isEnabled()
    assert preview.chapters.isVisible()
    assert preview.chapters.itemText(2).endswith("Inspect")
    assert not window.busy
    preview.chapters.setCurrentIndex(2)
    wait_for(lambda: abs(preview._shown_ms - 1500) < 5)
    x = (preview.slider.width() - 1) // 3
    position = QPointF(x, preview.slider.height() // 2)
    no_button = Qt.MouseButton.NoButton
    QApplication.sendEvent(preview.slider, QMouseEvent(
        QEvent.Type.MouseMove, position, position, no_button, no_button, Qt.KeyboardModifier.NoModifier,
    ))
    hover = round(1000 * x / (preview.slider.width() - 1))
    hovered_ms = round(hover * preview._last_seek)
    wait_for(lambda: preview._shown_ms == hovered_ms)
    assert preview.slider.value() != hover
    for position in (200, 450, 750, 930):
        preview.slider.setValue(position)
    expected = round(.93 * preview._last_seek * 1000)
    wait_for(lambda: preview._shown_ms == expected)
    preview.slider.setValue(360)
    window.show_page("overview")
    assert preview.isHidden() and preview.source is None
    wait_for(lambda: preview._active is None)


def test_test_set_comparison_export_and_return_from_annotation(window, tmp_path, monkeypatch):
    original = tmp_path / "editor-project"
    _dataset(original)
    window.open_path(original)
    wait_for(lambda: not window.busy)
    project = window.project

    dataset = tmp_path / "test-project"
    _dataset(dataset, split="test")
    config = dataset / "test.yaml"
    config.write_text("test: images/test\nnames: [工件]\n", encoding="utf-8")
    model = tmp_path / "first.onnx"
    comparison = tmp_path / "second.onnx"
    model.touch()
    comparison.touch()

    def predict(path, samples, **_options):
        sample, = samples
        assert sample.key == "test/scene.png"
        guess = (Prediction(0, .9, .75, .5, .25, .4) if path == model
                 else Prediction(0, .9, .2, .5, .22, .38))
        return PredictionSet(("工件",), (ImagePrediction(sample, (guess,)),))

    monkeypatch.setattr("boxlens.evaluation.predict_dataset", predict)
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *_args: str(tmp_path))
    window.show_page("evaluation")
    page = window.pages["evaluation"]
    assert _drop(page.settings, QUrl.fromLocalFile(str(config)))
    assert _drop(page.settings, QUrl.fromLocalFile(str(model)))
    page.run_button.click()
    wait_for(lambda: not window.busy)
    assert page.result.counts == (0, 1, 1)
    wait_for(lambda: not page.preview.picture.pixmap().isNull())
    before = _visible_windows()
    page.enlarge_button.click()
    assert page._listing.isHidden()
    assert _visible_windows() == before
    page.enlarge_button.click()
    assert page._listing.isVisible()

    page.export_button.click()
    wait_for(lambda: not window.busy)
    with (page.report_path / "results.csv").open(encoding="utf-8-sig", newline="") as stream:
        row, = csv.DictReader(stream)
    assert (row["image"], row["fp"], row["fn"]) == ("test/scene.png", "1", "1")
    assert (page.report_path / row["comparison"]).is_file()

    page.filter.setCurrentText("有漏检")
    page.edit_button.click()
    wait_for(lambda: not window.busy)
    assert window.active_page == "annotation"
    assert window.annotation.current_sample.key == "test/scene.png"
    window.annotation.return_button.click()
    wait_for(lambda: not window.busy)
    assert window.active_page == "evaluation"
    assert window.project == project
    assert page.filter.currentText() == "有漏检"
    assert page._selected_key() == "test/scene.png"

    page.set_comparison_model(comparison)
    page.run_button.click()
    wait_for(lambda: not window.busy)
    assert page.result.map50 == 0
    assert page.wipe_button.isVisible()
    page.wipe_button.click()
    wait_for(lambda: page.preview.wipe._layers is not None)
    wipe = page.preview.wipe
    assert wipe.isVisible() and page.preview.picture.isHidden()
    midpoint_y = wipe.height() // 2
    QTest.mouseClick(wipe, Qt.MouseButton.LeftButton, pos=QPoint(wipe.width() // 4, midpoint_y))
    assert 24 <= page.preview.slider.value() <= 25
    QTest.keyClick(page.preview.slider, Qt.Key.Key_End)
    assert page.preview.slider.value() == 100
    page.wipe_button.click()
    assert page.preview.picture.isVisible()
    page.run_choice.setCurrentText("模型 B")
    assert page.result.map50 == 1
    page.metrics_button.click()
    assert page._workspace.currentWidget() == page._metrics
    assert _visible_windows() == before
    page.export_button.click()
    wait_for(lambda: not window.busy)
    assert (page.report_path / "comparison.csv").is_file()
    assert (page.report_path / "model-a" / "results.csv").is_file()
    assert (page.report_path / "model-b" / "results.csv").is_file()
