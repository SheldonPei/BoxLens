"""Runtime diagnostics in the project overview."""

from PyQt6.QtCore import QModelIndex
from PyQt6.QtWidgets import QApplication, QFrame, QPlainTextEdit

from ..environment import ENVIRONMENT_COMPONENTS, check_environment
from .common import button, card, column, row, table, text_label
from .motion import SmoothProgress
from .overlays import fade_in


STATUS_LABELS = {"ok": "可用", "warning": "注意", "missing": "未安装", "error": "异常", "info": "信息"}
ATTENTION = {"warning", "missing", "error"}
DEVICE_COMPONENTS = ("CUDA", "PyTorch", "NVIDIA GPU", "TorchVision")
DISPLAY_ORDER = DEVICE_COMPONENTS + tuple(name for name in ENVIRONMENT_COMPONENTS if name not in DEVICE_COMPONENTS)


class EnvironmentPanel(QFrame):
    def __init__(self, host):
        super().__init__()
        self.host = host
        self.control = self.job = None
        self.results = {}
        self.setProperty("role", "card")
        layout = column(self, margins=(13, 8, 13, 10), spacing=6)
        header = row()
        header.addWidget(text_label("环境检测", "section"))
        header.addStretch()
        self.status = text_label("尚未检测", "badge")
        header.addWidget(self.status)
        self.attention = button("只看需处理", self._draw_rows, "chip")
        self.attention.setCheckable(True)
        self.attention.setEnabled(False)
        header.addWidget(self.attention)
        self.refresh_button = button("检测环境", lambda: self.run())
        header.addWidget(self.refresh_button)
        layout.addLayout(header)
        self.progress = SmoothProgress(motion_enabled=host.motion_enabled)
        self.progress.setTextVisible(False)
        self.progress.setAccessibleName("环境检测进度")
        self.progress.hide()
        layout.addWidget(self.progress)
        self.empty = text_label("当前没有需要处理的组件。", "muted")
        self.empty.hide()
        layout.addWidget(self.empty)
        self.view, self.model = table(("组件", "状态", "版本与说明"), stretch=2)
        self.view.verticalHeader().setDefaultSectionSize(25)
        self.view.setColumnWidth(0, 128)
        self.view.setColumnWidth(1, 78)
        self.view.selectionModel().currentChanged.connect(self._show_detail)
        self.model.set_rows((name, "待检测", "") for name in DISPLAY_ORDER)
        layout.addWidget(self.view, 1)
        self.details = card()
        detail_layout = column(self.details, margins=(9, 4, 9, 6), spacing=3)
        detail_header = row()
        self.detail_title = text_label("", "caption")
        self.detail_state = text_label("", "badge")
        detail_header.addWidget(self.detail_title)
        detail_header.addWidget(self.detail_state)
        detail_header.addStretch()
        self.copy_detail = button("复制详情", self._copy_detail, "flat")
        detail_header.addWidget(self.copy_detail)
        detail_header.addWidget(button("收起", self._hide_detail, "flat"))
        detail_layout.addLayout(detail_header)
        self.detail = QPlainTextEdit()
        self.detail.setReadOnly(True)
        self.detail.setAccessibleName("所选组件的检测详情")
        self.detail.setMaximumHeight(66)
        detail_layout.addWidget(self.detail)
        self.details.hide()
        layout.addWidget(self.details)
        self.host.jobs.progress.connect(self._progress)
        self.host.jobs.settled.connect(self._settled)

    def run(self, control=None):
        def work(progress, cancelled):
            return check_environment(progress=progress, cancelled=cancelled)

        if self.host.start_job("环境检测", work, self._show_results, blocking=False):
            self.job = self.host.jobs.thread
            self.control = control or self.refresh_button
            self.control.setEnabled(False)
            self.control.setText("正在检测…")
            self.status.setText("正在检查当前环境…")
            self.progress.setRange(0, 0)
            self.progress.show()
        else:
            self.status.setText("另一个任务正在运行，结束后可重新检测。")

    def _progress(self, done, total, _message):
        if self.job is not None and total > 0:
            self.progress.setRange(0, 1000)
            self.progress.setValue(1000 * min(total, max(0, done)) // total)
            self.status.setText(f"检测中 {min(total, done)}/{total}")

    def _settled(self, status, _value):
        if self.job is None:
            return
        self.job = None
        self.control.setEnabled(True)
        self.control.setText("重新检测")
        self.control = None
        self.progress.hide()
        if status != "success":
            self.status.setText("检测已取消。" if status == "cancelled" else "检测未完成，请重新检测。")

    def _show_results(self, rows):
        self.results = {item.name: item for item in rows}
        self.attention.setEnabled(bool(rows))
        self._draw_rows()
        attention = sum(item.status in ATTENTION for item in rows)
        self.status.setText(f"已检查 {len(rows)} 项" + (f" · {attention} 项需要留意" if attention else ""))

    def _draw_rows(self):
        index = self.view.currentIndex()
        selected = self.model.rows[index.row()][0] if index.isValid() and index.row() < len(self.model.rows) else None
        names = [name for name in DISPLAY_ORDER if name in self.results and (
            not self.attention.isChecked() or self.results[name].status in ATTENTION
        )]
        self.model.set_rows(
            (name, STATUS_LABELS[self.results[name].status], " · ".join(self.results[name].detail.splitlines()))
            for name in names
        )
        self.empty.setVisible(self.attention.isChecked() and not names)
        self.details.hide()
        if selected in names:
            self.view.setCurrentIndex(self.model.index(names.index(selected), 0))

    def _show_detail(self, index, _previous):
        item = self.results.get(self.model.rows[index.row()][0]) if index.isValid() and index.row() < len(self.model.rows) else None
        previous = self.details.isVisible()
        if item:
            self.detail_title.setText(item.name)
            self.detail_state.setText(STATUS_LABELS[item.status])
            self.copy_detail.setText("复制详情")
        self.detail.setPlainText(item.detail if item else "")
        self.details.setVisible(item is not None)
        if item is not None and not previous:
            fade_in(self.details, self.host.motion_enabled())

    def _hide_detail(self):
        self.view.clearSelection()
        self.view.setCurrentIndex(QModelIndex())
        self.details.hide()

    def _copy_detail(self):
        QApplication.clipboard().setText(self.detail.toPlainText())
        self.copy_detail.setText("✓ 已复制")
