"""Training settings, progress and artifacts for the local detection page."""

from __future__ import annotations

from collections import deque
from dataclasses import fields
from pathlib import Path
from threading import Event

from PyQt6.QtCore import pyqtSignal, QStandardPaths, Qt, QUrl
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import (
    QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout, QLineEdit, QPlainTextEdit,
    QScrollArea, QSpinBox, QSplitter, QWidget,
)

from ..data import Cancelled
from ..training import (
    OPTIMIZERS, TrainingOptions, export_onnx, find_training_yaml, list_training_runs, resume_options, train_detector,
)
from .common import Page, button, card, checkbox, column, row, table, text_label
from .motion import MotionTabs, SmoothProgress
from .training_metrics import TrainingMetrics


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
    updated = pyqtSignal(int, int, str)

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
        self.history_button = button("训练历史", self._show_history, "flat")
        self.header.addWidget(self.history_button)
        self.header.addWidget(self.cancel_button)
        self.header.addWidget(self.run_button)

        workspace = self.workspace = QSplitter(Qt.Orientation.Horizontal)
        workspace.setChildrenCollapsible(False)
        self.tabs = MotionTabs(motion_enabled=getattr(host, "motion_enabled", lambda: False))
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
        workspace.addWidget(self.tabs)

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
        self.progress = SmoothProgress(motion_enabled=getattr(host, "motion_enabled", lambda: False))
        self.progress.setAccessibleName("训练轮数进度")
        self.progress.setRange(0, 1)
        self.progress.setValue(0)
        self.progress.setTextVisible(False)
        view.addWidget(self.progress)
        self.logs = deque(maxlen=300)
        self.monitor_tabs = MotionTabs(motion_enabled=getattr(host, "motion_enabled", lambda: False))
        logs_page = QWidget()
        logs_pane = column(logs_page, margins=(1, 4, 1, 0), spacing=4)
        filters = row()
        self.log_filter = QLineEdit()
        self.log_filter.setPlaceholderText("筛选日志…")
        self.log_filter.setClearButtonEnabled(True)
        self.log_filter.textChanged.connect(self._filter_log)
        self.log_count = text_label("0 条", "badge")
        filters.addWidget(self.log_filter, 1)
        filters.addWidget(self.log_count)
        logs_pane.addLayout(filters)
        self.activity = QPlainTextEdit()
        self.activity.setAccessibleName("训练进度和指标记录")
        self.activity.setReadOnly(True)
        self.activity.setPlaceholderText("训练轮次和验证指标会显示在这里。")
        self.activity.setMaximumBlockCount(300)
        logs_pane.addWidget(self.activity, 1)
        self.metrics_view = TrainingMetrics()
        self.monitor_tabs.addTab(logs_page, "日志")
        self.monitor_tabs.addTab(self.metrics_view, "指标趋势")
        view.addWidget(self.monitor_tabs, 1)
        artifact_row = row()
        self.open_output = button("打开输出目录", self._open_output)
        self.open_metrics = button("查看指标 CSV", self._open_metrics)
        self.use_best = button("用于 AI 标注", self._use_best)
        self.evaluate_best = button("跑测试集", self._evaluate_best)
        self.export_best = button("导出 ONNX…", lambda: self._export_model(self._best_path))
        self.open_output.setEnabled(False)
        self.open_metrics.setEnabled(False)
        self.use_best.setEnabled(False)
        self.evaluate_best.setEnabled(False)
        self.export_best.setEnabled(False)
        artifact_row.addWidget(self.open_output)
        artifact_row.addWidget(self.open_metrics)
        artifact_row.addStretch()
        view.addLayout(artifact_row)
        model_actions = row()
        for control in (self.use_best, self.evaluate_best, self.export_best):
            model_actions.addWidget(control)
        model_actions.addStretch()
        view.addLayout(model_actions)
        monitor.setMinimumWidth(260)
        workspace.addWidget(monitor)
        workspace.setStretchFactor(0, 3)
        workspace.setStretchFactor(1, 2)
        self.body.addWidget(workspace, 1)

        self.history_panel = card()
        history_layout = column(self.history_panel, margins=(12, 10, 12, 10))
        history_head = row()
        history_head.addWidget(text_label("训练历史", "section"), 1)
        history_head.addWidget(button("返回训练", self._hide_history))
        history_layout.addLayout(history_head)
        self.history_view, self.history_model = table(("运行目录", "轮次", "设备", "最佳权重", "检查点"))
        history_layout.addWidget(self.history_view, 1)
        self.history_runs = ()
        self.history_status = text_label("", "caption")
        history_layout.addWidget(self.history_status)
        history_actions = row()
        for caption, callback in (
            ("打开目录", lambda run: self._open(run.directory)),
            ("指标 CSV", lambda run: self._open(run.metrics)),
            ("导出 ONNX…", lambda run: self._export_model(run.best or run.last)),
            ("断点续训", self._resume),
        ):
            history_actions.addWidget(button(caption, lambda _checked=False, action=callback: self._with_run(action)))
        history_actions.addStretch()
        history_layout.addLayout(history_actions)
        self.body.addWidget(self.history_panel, 1)
        self.history_panel.hide()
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
        self._suggested = find_training_yaml(dataset) if dataset is not None else None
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
        if settings["imgsz"] % 32:
            raise ValueError("输入尺寸必须是 32 的倍数。")
        return TrainingOptions(Path(self.data_path.text()), Path(self.model_file.text()),
                               Path(self.output_path.text()), **settings)

    def _start(self):
        if not self.run_button.isEnabled():
            return
        if self.host.busy:
            self.host.notice("另一个任务正在运行。可在任务中心查看进度或取消。")
            return
        try:
            options = self._read_options()
        except ValueError as error:
            self.host.report_error(str(error))
            return
        self._start_training(options)

    def _start_training(self, options):
        if self.host.busy:
            return
        if not self.host.confirm_checkpoint(options.weights):
            return
        self._hide_history()
        self._training_data = options.data
        stop = Event()
        self._stop = stop
        self._run_dir = self._metrics_path = None
        self._best_path = None
        self.open_output.setEnabled(False)
        self.open_metrics.setEnabled(False)
        self.use_best.setEnabled(False)
        self.evaluate_best.setEnabled(False)
        self.export_best.setEnabled(False)
        self._update_actions()
        self.tabs.setEnabled(False)
        self.history_button.setEnabled(False)
        self.cancel_button.setEnabled(True)
        self.cancel_button.show()
        self.logs.clear()
        self.log_filter.clear()
        self._filter_log()
        self.metrics_view.set_file(None)
        self.monitor_tabs.setCurrentIndex(0)
        self.progress.setRange(0, options.epochs)
        self.progress.setValue(0)
        self.epoch_counter.setText(f"0 / {options.epochs}")
        self.status.setText("正在恢复训练" if options.resume_run else "正在启动训练")

        def run(progress, cancelled):
            def update(done, total, message):
                self.updated.emit(done, total, message)
                progress(done, total, message)

            try:
                return train_detector(options, progress=update, cancelled=lambda: stop.is_set() or cancelled())
            except Exception as error:
                return error

        title = "断点续训" if options.resume_run else "训练目标检测模型"
        started = self.host.start_job(title, run, self._finish, notify=True, blocking=False)
        if started is False:
            self._reset_controls()
            self.status.setText("另一个任务正在运行")

    def cancel_training(self):
        if self._stop is not None:
            self._stop.set()
            self.host.cancel_job()
            self.cancel_button.setEnabled(False)
            self.status.setText("正在取消训练…")

    def _reset_controls(self):
        self._stop = None
        self.tabs.setEnabled(True)
        self.history_button.setEnabled(True)
        self.cancel_button.hide()
        self._update_actions()

    def _show_progress(self, done, total, message):
        if self._stop is None:
            return
        self.progress.setRange(0, total)
        self.progress.setValue(done)
        self.epoch_counter.setText(f"{done} / {total}")
        self.status.setText(message)
        self._append_log(message)

    def _append_log(self, message):
        was_full = len(self.logs) == self.logs.maxlen
        self.logs.append(message)
        query = self.log_filter.text().strip().casefold()
        if not query and not was_full:
            self.activity.appendPlainText(message)
            self.log_count.setText(f"{len(self.logs)} 条")
        else:
            self._filter_log()

    def _filter_log(self):
        query = self.log_filter.text().strip().casefold()
        values = [message for message in self.logs if query in message.casefold()]
        self.activity.setPlainText("\n".join(values))
        self.log_count.setText(f"{len(values)} / {len(self.logs)} 条" if query else f"{len(values)} 条")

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
            self._append_log(str(value))
            self.host.report_error(str(value))
        else:
            self._metrics_path = value.metrics
            self.metrics_view.set_file(value.metrics)
            self._best_path = value.best
            self.open_metrics.setEnabled(value.metrics is not None)
            self.use_best.setEnabled(value.best is not None and hasattr(self.host, "use_model"))
            self.evaluate_best.setEnabled(value.best is not None)
            self.export_best.setEnabled(value.best is not None)
            self.progress.setValue(value.epochs_completed)
            self.epoch_counter.setText(f"{value.epochs_completed} / {self.progress.maximum()}")
            self.status.setText(f"训练完成 · {value.epochs_completed} 轮")
            for name, path in (("最佳权重", value.best), ("最终权重", value.last), ("验证指标", value.metrics)):
                if path is not None:
                    self._append_log(f"{name}  ·  {path.relative_to(value.directory)}")
            self.host.notice(f"训练完成：{value.directory}")

    def _open_output(self):
        self._open(self._run_dir)

    def _open_metrics(self):
        self._open(self._metrics_path)

    def _use_best(self):
        if self._best_path is not None:
            self.host.use_model(self._best_path, "ai")

    def _evaluate_best(self):
        if self._best_path is not None:
            self.host.use_model(self._best_path, "evaluation", data_yaml=self._training_data)

    def reset_layout(self):
        self.workspace.setSizes([600, 400])

    def _show_history(self):
        if self.host.busy:
            return
        output = self.output_path.text()
        if not output or not Path(output).is_dir():
            output = QFileDialog.getExistingDirectory(self, "选择训练输出的上级目录")
        if not output:
            return

        def complete(runs):
            self.history_runs = runs
            self.history_model.set_rows(
                (run.directory.name, f"{run.completed} / {run.epochs or '—'}", run.device,
                 run.best.name if run.best else "—", run.last.name if run.last else "—")
                for run in runs
            )
            self.history_status.setText(output if runs else "此目录下暂无 BoxLens 训练记录")
            self.workspace.hide()
            self.history_panel.show()
            if runs:
                self.history_view.selectRow(0)

        self.host.start_job("读取训练历史", lambda _progress, _stop: list_training_runs(Path(output)), complete)

    def _hide_history(self):
        self.history_panel.hide()
        self.workspace.show()

    def _with_run(self, action):
        index = self.history_view.currentIndex()
        if index.isValid():
            action(self.history_runs[index.row()])

    def _resume(self, run):
        try:
            options = resume_options(run)
        except ValueError as error:
            self.host.report_error(str(error))
            return
        self._start_training(options)

    def _export_model(self, weights):
        if weights is None or self.host.busy:
            return
        size = self.controls["imgsz"].value()
        if size % 32:
            self.host.report_error("输入尺寸必须是 32 的倍数。")
            return
        if not self.host.confirm_checkpoint(weights):
            return
        value, _ = QFileDialog.getSaveFileName(self, f"导出固定输入 {size} × {size} ONNX",
                                               str(weights.with_suffix(".onnx")), "ONNX 模型 (*.onnx)")
        if value:
            destination = Path(value)
            if destination.suffix.lower() != ".onnx":
                destination = destination.with_name(destination.name + ".onnx")
            self.host.start_job(
                "导出 ONNX",
                lambda progress, stop: export_onnx(weights, destination, image_size=size, progress=progress, cancelled=stop),
                lambda path: self.host.notice(f"已导出 ONNX · {path}"),
                notify=True,
            )

    def _open(self, path):
        if path is not None and not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
            self.host.report_error(f"无法打开：{path}")
