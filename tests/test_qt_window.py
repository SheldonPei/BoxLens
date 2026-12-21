from threading import Event
from time import sleep

from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QMainWindow

from boxlens.data import Cancelled
from boxlens.training import TrainingResult
from conftest import wait_for


def test_pages_share_the_main_window_and_fit_at_minimum_size(window, qt_app):
    assert isinstance(window, QMainWindow)
    for key, page in window.pages.items():
        window.navigation[key].click()
        qt_app.processEvents()
        assert window.active_page == key
        assert window.stack.currentWidget() is page
        assert page.minimumSizeHint().width() <= page.width(), key
        assert page.minimumSizeHint().height() <= page.height(), key
        assert [widget for widget in qt_app.topLevelWidgets() if widget.isVisible()] == [window]
    assert [window.pages["settings"].tabs.tabText(index) for index in range(3)] == [
        "常规", "标注与快捷键", "关于与更新",
    ]


def test_support_toggle_does_not_open_another_window_or_leave_the_page(window, qt_app):
    window.navigation["training"].click()
    page = window.pages["training"]
    page.controls["epochs"].setValue(24)
    support = window.sponsor_button
    mouse = Qt.MouseButton.LeftButton
    assert window.sponsor_panel is None

    QTest.mouseClick(support, mouse)
    panel = window.sponsor_panel
    assert panel.isVisible() and panel.window() is window
    assert window.centralWidget().rect().contains(panel.geometry())
    assert window.stack.currentWidget() is page
    assert [widget for widget in qt_app.topLevelWidgets() if widget.isVisible()] == [window]
    QTest.mouseClick(support, mouse)
    assert panel.isHidden()

    QTest.mouseClick(support, mouse)
    QTest.keyClick(support, Qt.Key.Key_Escape)
    assert panel.isHidden()
    QTest.mouseClick(support, mouse)
    QTest.mouseClick(page.title, mouse)
    assert panel.isHidden()
    QTest.mouseClick(support, mouse)
    window.navigation["overview"].click()
    assert panel.isHidden()
    window.navigation["training"].click()
    assert page.controls["epochs"].value() == 24


def test_activity_remains_reachable_during_blocking_job(window):
    started = Event()

    def work(progress, cancelled):
        progress(1, 10**10, "复制文件")
        started.set()
        while not cancelled():
            sleep(.01)
        raise Cancelled("任务已取消。")

    window.start_job("测试任务", work, lambda _: None)
    wait_for(started.is_set)
    assert not window.opener.isEnabled()
    window.activity_button.click()
    assert window.stack.currentWidget() is window.activity
    assert window.activity.cancel.isEnabled()
    window.activity.cancel.click()
    wait_for(lambda: not window.busy)
    assert window.activity.model.rows[0][:2] == ("测试任务", "已取消")
    assert window.opener.isEnabled()


def test_training_tracks_progress_validates_size_and_hands_off_best_weights(window, tmp_path, monkeypatch):
    from boxlens.ui import training

    page = window.pages["training"]
    window.show_page("training")
    data, weights, best = (tmp_path / name for name in ("data.yaml", "model.pt", "best.pt"))
    trusted = []
    monkeypatch.setattr(window, "confirm_checkpoint", lambda path: trusted.append(path) or True)
    page.set_data_yaml(data)
    page.set_weights(weights)
    page.output_path.setText(str(tmp_path))
    page.controls["imgsz"].setValue(33)
    page.run_button.click()
    assert not trusted
    assert "32" in window.errors.pop()

    def train(options, *, progress, cancelled):
        assert options.data == data and options.weights == weights
        assert not cancelled()
        progress(1, 2, "轮次 1")
        progress(2, 2, "轮次 2")
        return TrainingResult(tmp_path, 2, best, None, None)

    monkeypatch.setattr(training, "train_detector", train)
    page.controls["imgsz"].setValue(640)
    page.controls["epochs"].setValue(2)
    page.run_button.click()
    wait_for(lambda: not window.busy)
    assert trusted == [weights]
    assert "轮次 2" in page.activity.toPlainText()
    assert page.export_best.isEnabled() and page.evaluate_best.isEnabled()
    models = []
    monkeypatch.setattr(window, "use_model", lambda *args, **kwargs: models.append((args, kwargs)))
    page.evaluate_best.click()
    assert models == [((best, "evaluation"), {"data_yaml": data})]
