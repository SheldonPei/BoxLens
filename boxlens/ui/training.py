"""Training settings, progress and artifacts for the local detection page."""

from __future__ import annotations

from dataclasses import fields
from pathlib import Path
from threading import Event

from PySide6.QtCore import QSettings, Signal, QStandardPaths, Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout, QLineEdit, QPlainTextEdit,
    QProgressBar, QScrollArea, QSpinBox, QTabWidget, QWidget,
)

from ..data import Cancelled
from ..training import OPTIMIZERS, TrainingOptions, find_training_yaml, train_detector
from .annotation import DockWorkspace
from .common import Page, button, card, checkbox, column, row, text_label


_OPTIMIZATION = (
    ("初始学习率 · lr0", "lr0", .000001, 1., .001, 6),
    ("最终学习率比例 · lrf", "lrf", .000001, 1., .01, 6),
    ("动量 · momentum", "momentum", 0., .99999, .01, 5),
    ("权重衰减 · weight_decay", "weight_decay", 0., 1., .0001, 6),
)
_AUGMENTATION = (
    ("色相 · hsv_h", "hsv_h", 0., 1., .01, 3),
    ("饱和度 · hsv_s", "hsv_s", 0., 1., .05, 3),
    ("明度 · hsv_v", "hsv_v", 0., 1., .05, 3),
    ("旋转（度）· degrees", "degrees", 0., 180., 1., 1),
    ("平移 · translate", "translate", 0., 1., .05, 3),
    ("缩放 · scale", "scale", 0., 1., .05, 3),
    ("水平翻转 · fliplr", "fliplr", 0., 1., .05, 3),
    ("垂直翻转 · flipud", "flipud", 0., 1., .05, 3),
    ("拼图增强 · mosaic", "mosaic", 0., 1., .05, 3),
    ("混合增强 · mixup", "mixup", 0., 1., .05, 3),
)


class TrainingPage(Page):
    updated = Signal(int, int, str)

    def __init__(self, host):
        super().__init__("模型训练", "用本地数据和已有权重微调 YOLO 目标检测模型。")
        self.host = host
        self._suggested = None
        self._stop = None
        self._run_dir = None
        self._metrics_path = None
        self._best_path = None
        self._defaults = {field.name: field.default for field in fields(TrainingOptions)}
        self.controls = {}
        self.updated.connect(self._show_progress, Qt.ConnectionType.QueuedConnection)

        self.run_button = button("开始训练", self._start, "primary")
        self.cancel_button = button("取消训练", self.cancel_training)
        self.cancel_button.hide()
        panels = button("面板")
        self.header.addWidget(panels)
        self.header.addWidget(self.cancel_button)
        self.header.addWidget(self.run_button)

        workspace = DockWorkspace(getattr(host, "settings", QSettings("BoxLens", "BoxLens")), "training/workspace")
        self.tabs = QTabWidget()
        self.tabs.setAccessibleName("训练设置")
        basic, form = self._form_card()
        self.data_path = self._path_input("数据集配置", "选择含 train 和 val 的 YAML 文件")
        self.model_file = self._path_input("本地训练权重", "选择 Ultralytics .pt 权重")
        self.output_path = self._path_input("训练输出目录", "每次训练将在这里创建独立的结果目录")
        for label, control, action in (
            ("数据配置", self.data_path, self._choose_data),
            ("训练权重", self.model_file, self._choose_weights),
            ("保存位置", self.output_path, self._choose_output),
        ):
            field = row()
            field.addWidget(control, 1)
            field.addWidget(button("浏览…", action))
            form.addRow(label, field)
            control.textChanged.connect(self._update_actions)
            control.textChanged.connect(control.setToolTip)
        form.addRow("设备", self._combo("device", (
            ("自动（优先 NVIDIA GPU）", "auto"), ("CPU", "cpu"), ("NVIDIA GPU（CUDA）", "gpu"),
        )))
        form.addRow("训练轮数", self._integer("epochs", 1, 10000))
        form.addRow("输入尺寸（像素）", self._integer("imgsz", 32, 4096, 32))
        form.addRow("批次大小", self._integer("batch", 1, 4096))
        self.tabs.addTab(self._scroll(basic), "基本设置")

        advanced, form = self._form_card()
        form.addRow(text_label("优化与复现", "section"))
        optimizer = self._combo("optimizer", tuple(("自动" if name == "auto" else name, name)
                                                  for name in OPTIMIZERS))
        form.addRow("优化器", optimizer)
        tuning = text_label("选择具体优化器后，可手动调整初始学习率和动量。", "muted", wrap=True)
        form.addRow(tuning)
        for name, *limits in _OPTIMIZATION:
            form.addRow(name, self._decimal(*limits))
        optimizer.currentIndexChanged.connect(self._update_optimizer)
        self._update_optimizer()
        form.addRow("早停等待轮数", self._integer("patience", 0, 10000))
        self.controls["patience"].setSpecialValueText("关闭")
        form.addRow("读取数据的进程数", self._integer("workers", 0, 32))
        form.addRow("随机种子", self._integer("seed", 0, 2**31 - 1))
        plots = checkbox("生成训练曲线和验证图表", checked=self._defaults["plots"])
        self.controls["plots"] = plots
        form.addRow(plots)
        form.addRow(text_label("数据增强", "section"))
        for name, *limits in _AUGMENTATION:
            form.addRow(name, self._decimal(*limits))
        self.tabs.addTab(self._scroll(advanced), "高级设置")
        workspace.setCentralWidget(self.tabs)

        monitor = card()
        view = column(monitor, margins=(16, 14, 16, 14), spacing=10)
        heading = row()
        heading.addWidget(text_label("训练轮次", "section"))
        heading.addStretch()
        self.epoch_counter = text_label("0 / —", "muted")
        heading.addWidget(self.epoch_counter)
        view.addLayout(heading)
        self.status = text_label("等待开始训练", "muted", wrap=True)
        view.addWidget(self.status)
        self.progress = QProgressBar()
        self.progress.setAccessibleName("训练轮数进度")
        self.progress.setRange(0, 1)
        self.progress.setValue(0)
        self.progress.setTextVisible(False)
        view.addWidget(self.progress)
        self.activity = QPlainTextEdit()
        self.activity.setAccessibleName("训练进度和指标记录")
        self.activity.setReadOnly(True)
        self.activity.setPlaceholderText("训练轮次和验证指标会显示在这里。")
        self.activity.setMaximumBlockCount(300)
        view.addWidget(self.activity, 1)
        artifact_row = row()
        self.open_output = button("打开输出目录", self._open_output)
        self.open_metrics = button("查看指标 CSV", self._open_metrics)
        self.use_best = button("用于 AI 标注", self._use_best)
        self.open_output.setEnabled(False)
        self.open_metrics.setEnabled(False)
        self.use_best.setEnabled(False)
        artifact_row.addWidget(self.open_output)
        artifact_row.addWidget(self.open_metrics)
        artifact_row.addStretch()
        view.addLayout(artifact_row)
        view.addWidget(self.use_best)
        monitor.setMinimumWidth(260)
        workspace.add_panel("trainingProgress", "训练进度与结果", monitor, Qt.DockWidgetArea.RightDockWidgetArea, 380)
        panels.setMenu(workspace.panel_menu(panels))
        self.body.addWidget(workspace, 1)
        self._update_actions()

    @staticmethod
    def _form_card():
        panel = card()
        form = QFormLayout(panel)
        form.setContentsMargins(16, 16, 16, 16)
        form.setVerticalSpacing(12)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        return panel, form

    @staticmethod
    def _scroll(panel):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        content = QWidget()
        layout = column(content, margins=(0, 8, 0, 0))
        layout.addWidget(panel)
        layout.addStretch()
        scroll.setWidget(content)
        content.setAutoFillBackground(False)
        scroll.viewport().setAutoFillBackground(False)
        return scroll

    @staticmethod
    def _path_input(name, placeholder):
        field = QLineEdit()
        field.setAccessibleName(name)
        field.setPlaceholderText(placeholder)
        field.setReadOnly(True)
        return field

    def _combo(self, key, choices):
        field = QComboBox()
        field.setAccessibleName(key)
        for name, value in choices:
            field.addItem(name, value)
        field.setCurrentIndex(field.findData(self._defaults[key]))
        self.controls[key] = field
        return field

    def _integer(self, key, minimum, maximum, step=1):
        field = QSpinBox()
        field.setAccessibleName(key)
        field.setRange(minimum, maximum)
        field.setSingleStep(step)
        field.setValue(self._defaults[key])
        self.controls[key] = field
        return field

    def _decimal(self, key, minimum, maximum, step, decimals):
        field = QDoubleSpinBox()
        field.setAccessibleName(key)
        field.setDecimals(decimals)
        field.setRange(minimum, maximum)
        field.setSingleStep(step)
        field.setValue(self._defaults[key])
        self.controls[key] = field
        return field

    def _update_optimizer(self):
        manual = self.controls["optimizer"].currentData() != "auto"
        self.controls["lr0"].setEnabled(manual)
        self.controls["momentum"].setEnabled(manual)

    def set_dataset(self, dataset):
        old = self._suggested
        self._suggested = find_training_yaml(dataset)
        if not self.data_path.text() or (old is not None and self.data_path.text() == str(old)):
            self.data_path.setText(str(self._suggested) if self._suggested else "")

    def set_weights(self, path):
        self.model_file.setText(str(path) if path else "")

    def set_data_yaml(self, path):
        self.data_path.setText(str(path) if path else "")

    def _choose_data(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "选择 YOLO 训练配置", self.data_path.text(), "YOLO 数据配置 (*.yaml *.yml)"
        )
        if path:
            self.data_path.setText(path)

    def _choose_weights(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "选择训练权重", self.model_file.text(), "Ultralytics 权重 (*.pt)"
        )
        if path:
            self.set_weights(path)

    def _choose_output(self):
        location = self.output_path.text() or QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation)
        path = QFileDialog.getExistingDirectory(self, "选择训练输出目录", location)
        if path:
            self.output_path.setText(path)

    def _update_actions(self):
        self.run_button.setEnabled(self._stop is None and all(
            input_.text() for input_ in (self.data_path, self.model_file, self.output_path)
        ))

    def _read_options(self):
        settings = {}
        for key, control in self.controls.items():
            if isinstance(control, QComboBox):
                settings[key] = control.currentData()
            elif key == "plots":
                settings[key] = control.isChecked()
            else:
                settings[key] = control.value()
        return TrainingOptions(Path(self.data_path.text()), Path(self.model_file.text()),
                               Path(self.output_path.text()), **settings)

    def _start(self):
        if not self.run_button.isEnabled():
            return
        if self.host.busy:
            self.host.notice("另一个任务正在运行。可在任务中心查看进度或取消。")
            return
        options = self._read_options()
        if not self.host.confirm_checkpoint(options.weights):
            return
        stop = Event()
        self._stop = stop
        self._run_dir = self._metrics_path = None
        self._best_path = None
        self.open_output.setEnabled(False)
        self.open_metrics.setEnabled(False)
        self.use_best.setEnabled(False)
        self._update_actions()
        self.tabs.setEnabled(False)
        self.cancel_button.setEnabled(True)
        self.cancel_button.show()
        self.activity.clear()
        self.progress.setRange(0, options.epochs)
        self.progress.setValue(0)
        self.epoch_counter.setText(f"0 / {options.epochs}")
        self.status.setText("正在启动训练")

        def run(progress, cancelled):
            def update(done, total, message):
                self.updated.emit(done, total, message)
                progress(done, total, message)

            try:
                return train_detector(options, progress=update, cancelled=lambda: stop.is_set() or cancelled())
            except Exception as error:
                return error

        started = self.host.start_job("训练目标检测模型", run, self._finish, notify=True, blocking=False)
        if started is False:
            self._reset_controls()
            self.status.setText("另一个任务正在运行")

    def cancel_training(self):
        if self._stop is not None:
            self._stop.set()
            self.cancel_button.setEnabled(False)
            self.status.setText("正在取消训练…")

    def _reset_controls(self):
        self._stop = None
        self.tabs.setEnabled(True)
        self.cancel_button.hide()
        self._update_actions()

    def _show_progress(self, done, total, message):
        if self._stop is None:
            return
        self.progress.setRange(0, total)
        self.progress.setValue(done)
        self.epoch_counter.setText(f"{done} / {total}")
        self.status.setText(message)
        self.activity.appendPlainText(message)

    def _finish(self, value):
        self._reset_controls()
        self._run_dir = getattr(value, "directory", None)
        if self._run_dir is not None:
            self.open_output.setEnabled(True)
            self.open_output.setToolTip(str(self._run_dir))
        if isinstance(value, Cancelled):
            self.status.setText("训练已取消")
            self.host.notice("训练已取消。")
        elif isinstance(value, Exception):
            self.status.setText("训练未完成")
            self.activity.appendPlainText(str(value))
            self.host.report_error(str(value))
        else:
            self._metrics_path = value.metrics
            self._best_path = value.best
            self.open_metrics.setEnabled(value.metrics is not None)
            self.use_best.setEnabled(value.best is not None and hasattr(self.host, "use_model"))
            self.progress.setValue(value.epochs_completed)
            self.epoch_counter.setText(f"{value.epochs_completed} / {self.progress.maximum()}")
            self.status.setText(f"训练完成 · {value.epochs_completed} 轮")
            for name, path in (("最佳权重", value.best), ("最终权重", value.last), ("验证指标", value.metrics)):
                if path is not None:
                    self.activity.appendPlainText(f"{name}  ·  {path.relative_to(value.directory)}")
            self.host.notice(f"训练完成：{value.directory}")

    def _open_output(self):
        self._open(self._run_dir)

    def _open_metrics(self):
        self._open(self._metrics_path)

    def _use_best(self):
        if self._best_path is not None:
            self.host.use_model(self._best_path, "ai")

    def _open(self, path):
        if path is not None and not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
            self.host.report_error(f"无法打开：{path}")
