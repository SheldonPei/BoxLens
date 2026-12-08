"""Current work, recent results, and desktop notification delivery."""

from collections import deque
from datetime import datetime

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QDialog, QProgressBar, QSystemTrayIcon

from .common import button, card, column, row, table, text_label


RESULT_NAMES = {"success": "已完成", "error": "失败", "cancelled": "已取消", "partial": "部分完成"}


def progress_count(done, total):
    if total <= 0:
        return "正在处理"
    done = min(total, max(0, done))
    return f"{done:,} / {total:,} · {100 * done // total}%"


class ActivityDialog(QDialog):
    cancel_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("任务中心")
        self.resize(730, 460)
        self.current_title = ""
        self.records = deque(maxlen=100)
        layout = column(self, margins=(20, 18, 20, 16), spacing=14)
        layout.addWidget(text_label("任务中心", "title"))
        panel = card()
        pane = column(panel, margins=(14, 14, 14, 14), spacing=8)
        current = row()
        self.heading = text_label("当前没有运行中的任务", "section")
        self.cancel = button("取消任务", self.cancel_requested.emit)
        self.cancel.setEnabled(False)
        current.addWidget(self.heading, 1)
        current.addWidget(self.cancel)
        pane.addLayout(current)
        self.progress_text = text_label("", "muted", wrap=True)
        self.progress_bar = QProgressBar()
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setAccessibleName("当前任务完成比例")
        pane.addWidget(self.progress_text)
        pane.addWidget(self.progress_bar)
        self.progress_bar.hide()
        layout.addWidget(panel)
        layout.addWidget(text_label("最近任务", "section"))
        self.view, self.model = table(("任务", "状态", "结果", "完成时间"), stretch=2)
        self.view.setColumnWidth(0, 174)
        self.view.setColumnWidth(1, 92)
        self.view.setColumnWidth(3, 88)
        layout.addWidget(self.view, 1)

    def start(self, title):
        self.current_title = title
        self.heading.setText(title)
        self.cancel.setEnabled(True)
        self.progress_bar.show()
        self.update_progress(0, 0, "准备任务")

    def update_progress(self, done, total, message):
        if self.current_title:
            self.progress_bar.setRange(0, max(0, total))
            self.progress_bar.setValue(min(total, max(0, done)))
            self.progress_text.setText(f"{progress_count(done, total)}  ·  {message}")

    def cancelling(self):
        self.cancel.setEnabled(False)
        self.progress_text.setText("正在取消，等待当前步骤结束…")

    def finish(self, status, detail):
        if not self.current_title:
            return
        self.records.appendleft((self.current_title, RESULT_NAMES[status], detail, datetime.now().strftime("%H:%M:%S")))
        self.model.set_rows(self.records)
        self.current_title = ""
        self.heading.setText("当前没有运行中的任务")
        self.progress_text.clear()
        self.progress_bar.hide()
        self.cancel.setEnabled(False)


class DesktopNotifications:
    def __init__(self, window):
        self.window = window
        self.tray = None

    @staticmethod
    def available():
        return QSystemTrayIcon.isSystemTrayAvailable() and QSystemTrayIcon.supportsMessages()

    def show(self, title, detail, status="success"):
        if not self.available():
            return False
        if self.tray is None:
            self.tray = QSystemTrayIcon(self.window.windowIcon(), self.window)
            self.tray.setToolTip("框镜 BoxLens")
            self.tray.messageClicked.connect(self.window.show_activity)
            self.tray.show()
        level = QSystemTrayIcon.MessageIcon.Warning if status in {"error", "partial"} else QSystemTrayIcon.MessageIcon.Information
        self.tray.showMessage(f"框镜 · {title}", detail, level, 6500)
        return True
