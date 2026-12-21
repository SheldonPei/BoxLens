import os
import sys
from time import monotonic

import pytest


if sys.platform.startswith("linux") and not (os.getenv("DISPLAY") or os.getenv("WAYLAND_DISPLAY")):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def wait_for(predicate, timeout=8):
    from PyQt6.QtWidgets import QApplication
    from PyQt6.QtTest import QTest

    deadline = monotonic() + timeout
    while monotonic() < deadline:
        QApplication.processEvents()
        if predicate():
            return
        QTest.qWait(10)
    assert predicate(), "The Qt workflow did not finish before the timeout."


@pytest.fixture(scope="session")
def qt_app():
    from PyQt6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    return app


@pytest.fixture
def window(qt_app, tmp_path):
    from PyQt6.QtCore import QCoreApplication, QEvent
    from boxlens.ui.window import MainWindow

    class TestWindow(MainWindow):
        def report_error(self, message):
            self.errors.append(str(message))

    app_window = TestWindow(state_root=tmp_path / "app", native_effects=False)
    app_window.errors = []
    app_window.settings["notifications"] = False
    app_window.resize(1010, 650)
    app_window.show()
    qt_app.processEvents()
    yield app_window
    if app_window.busy:
        app_window.cancel_job()
        wait_for(lambda: not app_window.busy)
    app_window.hide()
    app_window.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    qt_app.processEvents()
    assert not app_window.errors
