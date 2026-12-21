from pathlib import Path
import tkinter as tk

from PIL import Image
import pytest

from boxlens.ctk_ui.common import NumberEntry
from boxlens.ctk_ui.window import MainWindow


@pytest.fixture
def window(tmp_path: Path, monkeypatch):
    (tmp_path / "images").mkdir()
    (tmp_path / "labels").mkdir()
    (tmp_path / "classes.txt").write_text("工件\n", encoding="utf-8")
    for index in range(3):
        Image.new("RGB", (32, 32)).save(tmp_path / "images" / f"{index}.png")
        (tmp_path / "labels" / f"{index}.txt").write_text("0 0.5 0.5 0.5 0.5\n")
    try:
        app = MainWindow(state_root=tmp_path / "app")
    except tk.TclError as error:
        if "display" in str(error):
            pytest.skip(f"Tk display unavailable: {error}")
        raise
    try:
        def unexpected_error(message):
            pytest.fail(message)

        monkeypatch.setattr(app, "report_error", unexpected_error)
        app.update()
        app.open_path(tmp_path)
        _until(app, lambda: not app.busy)
        yield app
    finally:
        app.destroy()


def test_customtkinter_entry_and_split_workflow(window):
    from customtkinter import CTk, CTkEntry

    app = window
    assert isinstance(app, CTk)
    app.show_page("split")
    page = app.pages["split"]
    assert all(isinstance(item, CTkEntry) for item in page.ratios)
    assert isinstance(page.seed, NumberEntry)
    page.ratios[0].variable.set("78")
    page.ratios[0]._nudge(1)
    page.ratios[1].variable.set("11")
    assert page.ratios[0].value() == 79
    page.run.invoke()
    _until(app, lambda: not app.busy)
    assert {item.split for item in page.plan.entries} == {"train", "val", "test"}


def test_batch_chooses_multiple_files_and_previews_only_those(window, monkeypatch):
    app = window
    app.show_page("batch")
    page = app.pages["batch"]
    assert page.action.get() == "删除指定类别的框"
    assert page.scope.get() == "整个数据集"
    monkeypatch.setattr("boxlens.ctk_ui.pages.choose_files", lambda *args: ("0.png", "2.png"))
    page.pick.invoke()
    page.run.invoke()
    _until(app, lambda: not app.busy)
    assert [change.sample.key for change in page.plan.changes] == ["0.png", "2.png"]
    assert all(sample.label_path.read_text() for sample in app.dataset.samples)


def test_activity_records_success_and_settings_have_all_tabs(window):
    from customtkinter import CTkTabview

    window.show_activity()
    assert window.activity_cancel.cget("state") == "disabled"
    window.rescan()
    assert window.activity_cancel.cget("state") == "normal"
    _until(window, lambda: not window.busy)
    assert window.activity_cancel.cget("state") == "disabled"
    window.show_settings()
    window.update()
    assert window.activity_table.tree.get_children()
    tabs, = (child for child in window.settings_window.winfo_children() if isinstance(child, CTkTabview))
    for name in ("常规", "标注与快捷键", "关于与更新"):
        assert tabs.tab(name).winfo_exists()
    assert window.jobs.entries[0][:2] == ("扫描数据集", "已完成")


def test_top_right_import_buttons_open_folder_and_yaml_dialogs_directly(window, monkeypatch):
    selected = []
    monkeypatch.setattr("tkinter.filedialog.askdirectory", lambda **_options: "dataset")
    monkeypatch.setattr("tkinter.filedialog.askopenfilename", lambda **_options: "data.yaml")
    monkeypatch.setattr(window, "open_path", selected.append)

    window.opener.invoke()
    window.yaml_opener.invoke()

    assert selected == ["dataset", "data.yaml"]
    window.rescan()
    assert window.opener.cget("state") == "disabled"
    assert window.yaml_opener.cget("state") == "disabled"
    _until(window, lambda: not window.busy)
    assert window.opener.cget("state") == "normal"
    assert window.yaml_opener.cget("state") == "normal"


def test_saving_and_confirming_negative_update_the_same_project(window):
    from boxlens.data import Box
    from boxlens.state import load_negatives

    window.show_page("annotation")
    window.geometry("1010x650")
    window.update()
    issues = window.annotation.issues
    panel = window.annotation.workspace.panels["properties"].frame
    assert issues.winfo_rooty() + issues.winfo_height() <= panel.winfo_rooty() + panel.winfo_height()
    sample = window.dataset.samples[0]
    assert window.save_annotation(sample, (Box(0, .5, .5, .35, .4),))
    _until(window, lambda: not window.busy)
    assert window.dataset.samples[0].boxes[0].width == .35
    assert str(.35) in sample.label_path.read_text()
    assert window.save_annotation(window.dataset.samples[0], ())
    _until(window, lambda: not window.busy)
    assert window.review_negative(window.dataset.samples[0], True)
    _until(window, lambda: not window.busy)
    assert window.dataset.samples[0].negative
    assert load_negatives(window._state_dir()) == {sample.key: sample.image_signature}


def test_split_parameter_panel_can_be_hidden_and_restored(window):
    window.show_page("split")
    page = window.pages["split"]
    window.update()
    panel = page.workspace.panels["options"].frame
    assert panel.winfo_height() >= panel.winfo_reqheight()
    page.workspace.set_panel("options", "hidden")
    window.update()
    assert not page.ratios[0].winfo_ismapped()
    page.reset_layout()
    window.update()
    assert page.ratios[0].winfo_ismapped()


def test_primary_page_titles_have_room_at_the_minimum_window_size(window):
    from customtkinter import CTkLabel

    def labels(widget):
        for child in widget.winfo_children():
            if isinstance(child, CTkLabel):
                yield child
            yield from labels(child)

    window.geometry("1010x650")
    for key, captions in (("overview", {"项目概览"}), ("quality", {"数据质检"}), ("training", {"模型训练"}),
                          ("models", {"模型库", "模型目录"})):
        window.show_page(key)
        window.update()
        title, = (item for item in labels(window.pages[key]) if item.cget("text") in captions and item.winfo_ismapped())
        left = title.winfo_rootx() - window.container.winfo_rootx()
        right = left + title.winfo_width()
        assert 16 <= left < right <= window.container.winfo_width() - 16, key
        assert title.winfo_rooty() - window.container.winfo_rooty() < 60, key


def test_ai_review_controls_stay_available_at_the_minimum_window_size(window):
    window.show_page("ai")
    window.geometry("1010x650")
    window.update()
    page = window.pages["ai"]
    assert page.mapping_button.winfo_ismapped()
    assert page.skipped_button.winfo_ismapped()


def test_overview_environment_check_shows_cuda_and_can_refresh(window, monkeypatch):
    from boxlens.environment import EnvironmentCheck

    checks = []

    def inspect(*, progress, cancelled):
        assert not cancelled()
        checks.append(True)
        progress(1, 1, "CUDA")
        return (EnvironmentCheck("CUDA", "warning", "当前 PyTorch 为 CPU 版。"),)

    monkeypatch.setattr("boxlens.ctk_ui.environment.check_environment", inspect)
    window.geometry("1010x650")
    window.show_page("overview")
    window.update()
    page = window.pages["overview"]
    assert page.environment_button.winfo_ismapped()
    panel = page.environment
    assert panel.winfo_ismapped()
    assert panel.winfo_toplevel() is window
    assert panel.table.tree.item("0", "values") == ("CUDA", "待检测", "")
    page.environment_button.invoke()
    _until(window, lambda: not window.busy)
    assert panel.table.tree.item("0", "values") == ("CUDA", "注意", "当前 PyTorch 为 CPU 版。")
    panel.table.select("CUDA")
    window.update()
    assert "CPU 版" in panel.detail.get("1.0", "end")
    page.environment_button.invoke()
    _until(window, lambda: not window.busy)
    assert len(checks) == 2


def test_sidebar_support_opens_compact_qr_only_on_click(window, monkeypatch):
    opened = []
    monkeypatch.setattr("boxlens.ctk_ui.window.webbrowser.open", lambda url: opened.append(url) or True)
    window.geometry("1010x650")
    window.update()
    support, repository, settings = window.sponsor_button, window.repository_button, window.settings_button
    assert all(item.winfo_ismapped() for item in (support, repository, settings))
    assert support.winfo_rooty() < repository.winfo_rooty() < settings.winfo_rooty()
    assert window.sponsor_window is None
    repository.invoke()
    assert opened == ["https://github.com/SheldonPei/BoxLens"]
    support.invoke()
    popup = window.sponsor_window
    _until(window, popup.winfo_viewable)
    assert popup.winfo_width() < window.winfo_width() // 3
    support.invoke()
    assert window.sponsor_window is popup
    popup.destroy()


def test_recognition_live_stop_keeps_the_preview_and_releases_the_task(window, tmp_path, monkeypatch):
    from threading import Event

    from boxlens.recognition import LiveFrame

    model_path = tmp_path / "recognize.pt"
    model_path.touch()
    allow_result = Event()
    released = Event()
    confirmed = []

    class Model:
        task = "segment"
        names = {0: "工件"}

        def __init__(self, path):
            self.path = path

        def live_frames(self, kind, source, options, stopped, *, preview):
            from time import sleep

            assert (kind, source, options.mode) == ("camera", 0, "auto")
            try:
                preview(Image.new("RGB", (32, 32), "blue"))
                while not stopped() and not allow_result.wait(.01):
                    pass
                if stopped():
                    return
                yield LiveFrame(Image.new("RGB", (32, 32)), 3.0, (), "cpu")
                while not stopped():
                    sleep(.01)
            finally:
                released.set()

    monkeypatch.setattr("boxlens.ctk_ui.recognition.RecognitionModel", Model)
    monkeypatch.setattr(window, "confirm_checkpoint", lambda path: confirmed.append(path) or True)
    window.use_model(model_path, "recognition")
    page = window.pages["recognition"]
    _until(window, lambda: page.model is not None)
    assert confirmed == [model_path]
    assert window.active_page == "recognition"
    page.source_buttons[2].invoke()
    _until(window, lambda: page._raw_photo is not None)
    assert page._photo is None
    allow_result.set()
    _until(window, lambda: page._photo is not None)
    page.stop_button.invoke()
    _until(window, lambda: not window.busy)
    assert released.is_set()
    assert page._photo is not None
    assert page.stop_button.cget("state") == "disabled"
    assert page.source_buttons[2].cget("state") == "normal"
    assert window.jobs.entries[0][:2] == ("识别 · 摄像头", "已取消")


def test_test_set_page_previews_and_exports_a_completed_run(window, tmp_path, monkeypatch):
    import csv

    from boxlens.inference import ImagePrediction, Prediction, PredictionSet

    dataset_root = tmp_path / "for-evaluation"
    image_dir = dataset_root / "images/test"
    label_dir = dataset_root / "labels/test"
    image_dir.mkdir(parents=True)
    label_dir.mkdir(parents=True)
    Image.new("RGB", (96, 64), "white").save(image_dir / "scene.png")
    (label_dir / "scene.txt").write_text("0 .2 .5 .22 .38\n", encoding="utf-8")
    config = dataset_root / "evaluation.yaml"
    config.write_text("test: images/test\nnames: [工件]\n", encoding="utf-8")
    weights = tmp_path / "model.onnx"
    weights.touch()

    def predict(path, samples, **_options):
        sample, = samples
        assert sample.key == "test/scene.png"
        guess = (Prediction(0, .9, .75, .5, .25, .4) if path == weights
                 else Prediction(0, .9, .2, .5, .22, .38))
        return PredictionSet(("工件",), (ImagePrediction(sample, (guess,)),))

    monkeypatch.setattr("boxlens.evaluation.predict_dataset", predict)
    monkeypatch.setattr("tkinter.filedialog.askdirectory", lambda **_options: str(tmp_path))
    window.geometry("1010x650")
    window.use_model(weights, "evaluation", data_yaml=config)
    window.update()
    assert window.active_page == "evaluation"
    page = window.pages["evaluation"]
    page.run_button.invoke()
    _until(window, lambda: not window.busy)
    assert page.result.counts == (0, 1, 1)
    assert page.preview.find_withtag("comparison")
    assert page.export_button.winfo_ismapped()
    assert len(page.result.images[0].true_positive_predictions) == 0

    page.export_button.invoke()
    _until(window, lambda: not window.busy)
    with (page.report_path / "results.csv").open(encoding="utf-8-sig", newline="") as stream:
        row, = csv.DictReader(stream)
    assert (row["image"], row["fp"], row["fn"]) == ("test/scene.png", "1", "1")
    assert (page.report_path / row["comparison"]).is_file()

    page.filter.set("有漏检")
    page._show_rows()
    origin = window.project
    page.edit_button.invoke()
    _until(window, lambda: not window.busy)
    assert window.active_page == "annotation"
    assert window.annotation.current_sample.key == "test/scene.png"
    window.annotation.return_button.invoke()
    _until(window, lambda: not window.busy)
    assert window.active_page == "evaluation"
    assert window.project == origin
    assert len(window.dataset.samples) == 3
    assert page.filter.get() == "有漏检"
    assert page.table.selected_keys() == ["test/scene.png"]

    page.set_comparison_model(tmp_path / "compare.onnx")
    page.run_button.invoke()
    _until(window, lambda: not window.busy)
    assert page.metrics_button.cget("text") == "模型对比…"
    assert page.result.map50 == 0
    page._select_run("模型 B")
    assert page.result.map50 == 1

    page.set_model(tmp_path / "second-model.onnx")
    assert page.result is None
    assert page.export_button.cget("state") == "disabled"


def test_evaluation_test_data_import_buttons_open_a_folder_or_yaml_directly(window, monkeypatch):
    page = window.pages["evaluation"]
    monkeypatch.setattr("tkinter.filedialog.askopenfilename", lambda **_options: "test.yaml")
    monkeypatch.setattr("tkinter.filedialog.askdirectory", lambda **_options: "test-data")

    page.yaml_button.invoke()
    assert page.source_value.get() == "test.yaml"

    page.source_button.invoke()
    assert page.source_value.get() == "test-data"
    assert page._use_folder


def _until(app, condition):
    import time

    stop = time.monotonic() + 10
    while time.monotonic() < stop:
        app.update()
        if condition():
            return
        time.sleep(.015)
    raise AssertionError("BoxLens job did not finish")
