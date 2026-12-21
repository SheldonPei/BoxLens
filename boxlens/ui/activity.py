"""Current work, recent results, and desktop notification delivery."""

from collections import deque
from datetime import datetime

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import QApplication, QButtonGroup, QSystemTrayIcon

from .common import Page, button, card, column, row, table, text_label
from .motion import SmoothProgress


RESULT_NAMES = {"success": "已完成", "error": "失败", "cancelled": "已取消", "partial": "部分完成"}


def progress_count(done, total):
    if total <= 0:
        return "正在处理"
    done = min(total, max(0, done))
    return f"{done:,} / {total:,} · {100 * done // total}%"


class ActivityPage(Page):
    cancel_requested = pyqtSignal()

    def __init__(self, motion_enabled=lambda: True):
        super().__init__("任务中心")
        self.current_title = ""
        self.records = deque(maxlen=100)
        layout = self.body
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
        self.progress_bar = SmoothProgress(motion_enabled=motion_enabled)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setAccessibleName("当前任务完成比例")
        pane.addWidget(self.progress_text)
        pane.addWidget(self.progress_bar)
        self.progress_bar.hide()
        layout.addWidget(panel)
        listing = row()
        listing.addWidget(text_label("最近任务", "section"))
        listing.addStretch()
        self.filter_group = QButtonGroup(self)
        self.status_filter = None
        for label in ("全部", "已完成", "失败", "已取消", "部分完成"):
            control = button(label, lambda _checked=False, status=label: self._set_filter(status), "chip")
            control.setCheckable(True)
            control.setChecked(label == "全部")
            self.filter_group.addButton(control)
            listing.addWidget(control)
        self.result_count = text_label("0 项", "badge")
        listing.addWidget(self.result_count)
        layout.addLayout(listing)
        self.view, self.model = table(("任务", "状态", "结果", "完成时间"), stretch=2)
        self.view.setColumnWidth(0, 174)
        self.view.setColumnWidth(1, 92)
        self.view.setColumnWidth(3, 88)
        layout.addWidget(self.view, 1)
        self.details = text_label("", "caption", wrap=True)
        self.copy_result = button("复制结果", self._copy_result, "flat")
        self.copy_result.setEnabled(False)
        result = row()
        result.addWidget(self.details, 1)
        result.addWidget(self.copy_result)
        layout.addLayout(result)
        self.view.selectionModel().currentChanged.connect(self._select_result)
        self._filter()

    def _set_filter(self, status):
        self.status_filter = None if status == "全部" else status
        self._filter()

    def _filter(self):
        results = [record for record in self.records if self.status_filter in (None, record[1])]
        self.model.set_rows(results)
        self.result_count.setText(f"{len(results)} 项")
        self._select_result(self.view.currentIndex())

    def _select_result(self, index, _previous=None):
        record = self.model.rows[index.row()] if index.isValid() else None
        self.copy_result.setEnabled(record is not None)
        self.copy_result.setText("复制结果")
        self.details.setText(record[2] if record else ("选择任务查看详情。" if self.model.rows else "暂无符合条件的任务。"))

    def _copy_result(self):
        if self.view.currentIndex().isValid():
            QApplication.clipboard().setText(self.details.text())
            self.copy_result.setText("已复制")

    def start(self, title):
        self.current_title = title
        self.heading.setText(title)
        self.cancel.setEnabled(True)
        self.progress_bar.show()
        self.update_progress(0, 0, "准备任务")

    def update_progress(self, done, total, message):
        if self.current_title:
            self.progress_bar.setRange(0, 1000 if total > 0 else 0)
            if total > 0:
                self.progress_bar.setValue(1000 * min(total, max(0, done)) // total)
            self.progress_text.setText(f"{progress_count(done, total)}  ·  {message}")

    def cancelling(self):
        self.cancel.setEnabled(False)
        self.progress_text.setText("正在取消，等待当前步骤结束…")

    def finish(self, status, detail):
        if not self.current_title:
            return
        self.records.appendleft((self.current_title, RESULT_NAMES[status], detail, datetime.now().strftime("%H:%M:%S")))
        self._filter()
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
