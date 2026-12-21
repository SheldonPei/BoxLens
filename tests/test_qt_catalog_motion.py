from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QPushButton
from PIL import Image

from conftest import wait_for
from boxlens.operations import plan_edit
from boxlens.ui.training_metrics import read_metrics


def test_native_command_palette_routes_and_respects_reduced_motion(window, qt_app):
    window.settings["motion"] = "reduced"
    window.command_button.click()
    palette = window.commands
    assert palette.isVisible() and palette.window() is window
    palette.search.setText("evaluation")
    assert palette.results.count() == 1
    QTest.keyClick(palette.search, Qt.Key.Key_Return)
    assert window.active_page == "evaluation"
    assert not palette.isVisible()
    assert window.stack.transition is None
    assert [widget for widget in qt_app.topLevelWidgets() if widget.isVisible()] == [window]

    window.command_button.click()
    palette.search.setText("impossible query")
    assert palette.results.count() == 0
    assert palette.empty.isVisible()
    QTest.keyClick(palette.search, Qt.Key.Key_Escape)
    assert not palette.isVisible()

    window.toggle_rail()
    assert window.rail.width() == 60 and not window.navigation["overview"].text()
    window.navigation["overview"].click()
    assert window.active_page == "overview"
    window.toggle_rail()
    assert window.rail.width() == 190 and window.navigation["overview"].text()

    window.command_button.click()
    palette.search.setText("导览")
    QTest.keyClick(palette.search, Qt.Key.Key_Return)
    assert window.guide.isVisible() and window.guide.highlight.isVisible()
    assert window.guide.counter.text() == "1 / 3"
    window.guide.next.click()
    assert window.guide.counter.text() == "2 / 3"
    QTest.keyClick(window.guide.next, Qt.Key.Key_Escape)
    assert not window.guide.isVisible()


def test_shell_animations_finish_without_covering_input(window, qt_app):
    window.settings["motion"] = "full"
    window.show_page("settings")
    assert window.stack.layer is not None
    assert window.stack.layer.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
    window.show_page("training")
    wait_for(lambda: window.stack.layer is None)
    assert window.active_page == "training"

    window.settings["appearance"] = "dark"
    window.apply_appearance(origin=window.command_button, force=True)
    assert window.theme_transition is not None
    wait_for(lambda: window.theme_transition is None)
    assert [widget for widget in qt_app.topLevelWidgets() if widget.isVisible()] == [window]


def test_activity_status_filters_and_in_window_notifications(window):
    window.settings["motion"] = "reduced"
    window.start_job("完成演示", lambda progress, stop: "完成", lambda _: None, notify=True)
    wait_for(lambda: not window.busy)
    assert window.toasts.items and window.toasts.items[0].window() is window
    window.show_activity()
    activity = window.activity
    activity._set_filter("失败")
    assert activity.model.rowCount() == 0
    activity._set_filter("已完成")
    assert activity.model.rowCount() == 1
    activity.view.setCurrentIndex(activity.model.index(0, 0))
    assert activity.copy_result.isEnabled()


def test_training_chart_reads_sorted_finite_epoch_metrics(tmp_path):
    path = tmp_path / "results.csv"
    path.write_text(" epoch , metrics/mAP50(B), train/box_loss\n2,0.4,0.2\n1,0.1,nan\n2,0.5,0.1\n", encoding="utf-8")
    assert read_metrics(path) == {
        "metrics/mAP50(B)": [(1, .1), (2, .5)],
        "train/box_loss": [(2, .1)],
    }


def test_write_notification_undoes_only_the_original_operation(window, tmp_path, monkeypatch):
    project = tmp_path / "dataset"
    (project / "images").mkdir(parents=True)
    (project / "labels").mkdir()
    (project / "classes.txt").write_text("object\n", encoding="utf-8")
    Image.new("RGB", (32, 32), "white").save(project / "images" / "one.png")
    label = project / "labels" / "one.txt"
    source = "0 0.5 0.5 0.25 0.25\n"
    label.write_text(source, encoding="utf-8")
    window.open_path(project)
    wait_for(lambda: not window.busy)

    monkeypatch.setattr(window, "_ask", lambda *_args: True)
    window.apply_batch(plan_edit(window.dataset, window.dataset.samples[0], ()), inplace=True)
    wait_for(lambda: not window.busy)
    assert not label.read_text(encoding="utf-8").strip()
    undo = next(child for child in window.toasts.items[0].findChildren(QPushButton) if child.text() == "撤销这次写入")
    undo.click()
    wait_for(lambda: not window.busy)
    assert label.read_text(encoding="utf-8") == source
