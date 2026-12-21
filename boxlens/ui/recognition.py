"""Recognize images and live sources with a local YOLO model."""

from collections import deque
from dataclasses import dataclass
from pathlib import Path
from queue import Empty, Full, Queue
from time import monotonic

from PyQt6.QtCore import QPointF, Qt, QTimer
from PyQt6.QtGui import QPainter, QPainterPath, QPalette, QPen
from PyQt6.QtWidgets import (
    QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout, QFrame, QLineEdit,
    QPlainTextEdit, QScrollArea, QSizePolicy, QSpinBox, QSplitter, QStackedWidget, QWidget,
)

from ..data import Cancelled
from ..recognition import IMAGE_EXTENSIONS, RecognitionModel, RecognitionOptions, validate_stream_url
from ..video import VIDEO_EXTENSIONS
from .common import Page, button, card, column, row, text_label
from .media_drop import LocalFileDrop
from .recognition_results import RecognitionResults, pil_pixmap


MODES = {"自动": "auto", "检测": "detect", "分割": "segment"}
SOURCES = {"images": "批量图片", "video": "本地视频", "camera": "摄像头", "desktop": "桌面", "stream": "视频流"}
LOAD_TITLE = "加载识别模型"


@dataclass(frozen=True)
class RecognitionRun:
    count: int
    failed: int
    images: bool
    cancelled: bool

    @property
    def status(self):
        if self.cancelled:
            return "已取消"
        if self.failed:
            return "部分完成" if self.count > self.failed else "失败"
        return "已完成"

    @property
    def summary(self):
        unit = "张图片" if self.images else "帧"
        detail = f"已处理 {self.count:,} {unit}"
        if self.failed:
            detail += f" · 失败 {self.failed:,} 张"
        return f"已停止 · {detail}" if self.cancelled else detail


@dataclass(frozen=True)
class Metrics:
    count: int = 0
    targets: int = 0
    last_targets: int = 0
    recent: float = 0
    total: float = 0
    fastest: float = float("inf")
    slowest: float = 0
    fps: float = 0
    device: str = ""

    def record(self, result, started):
        elapsed, found = result.elapsed_ms, len(result.detections)
        count = self.count + 1
        return Metrics(count, self.targets + found, found, elapsed, self.total + elapsed,
                       min(self.fastest, elapsed), max(self.slowest, elapsed),
                       count / max(.001, monotonic() - started), getattr(result, "device", "") or self.device)


def _combo(items):
    control = QComboBox()
    control.addItems(items)
    return control


def _decimal(value):
    control = QDoubleSpinBox()
    control.setRange(0, 1)
    control.setSingleStep(.05)
    control.setValue(value)
    return control


def _integer(value, maximum=2_147_483_647):
    control = QSpinBox()
    control.setRange(1, maximum)
    control.setValue(value)
    return control


class _LivePreview(QFrame):
    def __init__(self, hint):
        super().__init__()
        self._pixmap = None
        self.setProperty("role", "card")
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        layout = column(self, margins=(8, 8, 8, 8))
        self.hint = text_label(hint, "muted", wrap=True)
        self.hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.hint, 1)

    def show_frame(self, pixmap):
        self._pixmap = pixmap
        self.hint.setVisible(pixmap is None)
        self.update()

    def paintEvent(self, event):
        super().paintEvent(event)
        if self._pixmap is None:
            return
        size = self._pixmap.size().scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio)
        left, top = (self.width() - size.width()) // 2, (self.height() - size.height()) // 2
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.drawPixmap(left, top, size.width(), size.height(), self._pixmap)


class _ThroughputTrend(QWidget):
    def __init__(self):
        super().__init__()
        self.values = deque(maxlen=48)
        self._sampled_at = 0.0
        self.setFixedHeight(38)
        self.setAccessibleName("推理吞吐趋势")
        self.hide()

    def reset(self):
        self.values.clear()
        self._sampled_at = 0
        self.hide()

    def sample(self, fps):
        now = monotonic()
        if now - self._sampled_at < .25:
            return
        self._sampled_at = now
        self.values.append(fps)
        self.setToolTip(f"最近 {len(self.values)} 次采样 · {fps:.1f} FPS")
        self.show()
        self.update()

    def paintEvent(self, event):
        super().paintEvent(event)
        if not self.values:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(self.palette().color(QPalette.ColorRole.Mid), 1))
        baseline = self.height() - 5
        painter.drawLine(3, baseline, self.width() - 3, baseline)
        painter.setPen(QPen(self.palette().color(QPalette.ColorRole.Highlight), 2))
        height = max(1, baseline - 5)
        peak = max(1, max(self.values))
        spacing = (self.width() - 8) / max(1, len(self.values) - 1)
        points = [QPointF(4 + index * spacing, baseline - height * value / peak)
                  for index, value in enumerate(self.values)]
        line = QPainterPath(points[0])
        for point in points[1:]:
            line.lineTo(point)
        painter.drawPath(line)
        painter.drawEllipse(points[-1], 2, 2)


class RecognitionPage(Page):
    def __init__(self, host):
        super().__init__("模型识别", "用本地 YOLO 模型试跑检测或分割。")
        self.host = host
        self.model = None
        self._media_folder = str(Path.home())
        self._job = None
        self._errors = deque(maxlen=100)
        self._results = Queue(maxsize=48)
        self._latest_raw = deque(maxlen=1)
        self._latest_frame = deque(maxlen=1)
        self._latest_metrics = deque(maxlen=1)
        self._raw_photo = self._photo = None
        self._batch_total = self._batch_count = 0
        self._poll_timer = QTimer(self, interval=30)
        self._poll_timer.timeout.connect(self._poll)
        self.host.jobs.settled.connect(self._job_settled)

        self.log_button = button("识别日志", self._show_log)
        self.stop_button = button("停止", self._stop)
        self.choose_model = button("选择模型…", self._choose_model, "primary")
        for control in (self.log_button, self.stop_button, self.choose_model):
            self.header.addWidget(control)

        self._build_sources()
        self.workspace = QSplitter(Qt.Orientation.Horizontal)
        self.workspace.setChildrenCollapsible(False)
        self._build_previews()
        self._build_inspector()
        self.workspace.setSizes([720, 215])
        self.workspace.setStretchFactor(0, 1)
        self.body.addWidget(self.workspace, 1)
        self._set_controls()

    def _build_sources(self):
        self.drop_zone = LocalFileDrop(self._can_drop, self._drop)
        source_bar = row(self.drop_zone, margins=(8, 5, 8, 5), spacing=5)
        self.source_buttons = []
        sources = (("images", self._choose_images), ("video", self._choose_video),
                   ("camera", lambda: self._start("camera", 0)),
                   ("desktop", lambda: self._start("desktop", 1)), ("stream", self._choose_stream))
        for kind, command in sources:
            control = button(SOURCES[kind] + ("…" if kind in {"images", "video", "stream"} else ""), command)
            source_bar.addWidget(control)
            self.source_buttons.append(control)
        self.drop_hint = text_label("拖入模型、图片或视频", "muted")
        source_bar.addWidget(self.drop_hint, 1, Qt.AlignmentFlag.AlignRight)
        self.body.addWidget(self.drop_zone)

        self.stream_form = QWidget()
        controls = row(self.stream_form)
        self.stream_value = QLineEdit()
        self.stream_value.setPlaceholderText("RTSP、HTTP 或 HTTPS 视频流地址")
        self.stream_value.returnPressed.connect(self._submit_stream)
        controls.addWidget(self.stream_value, 1)
        controls.addWidget(button("开始识别", self._submit_stream, "primary"))
        controls.addWidget(button("取消", self.stream_form.hide))
        self.body.addWidget(self.stream_form)
        self.stream_form.hide()

    def _build_previews(self):
        surface = card()
        layout = column(surface, margins=(10, 10, 10, 10))
        self._view = QStackedWidget()
        self._output = QStackedWidget()
        self.gallery = RecognitionResults(motion_enabled=lambda: not self.host.busy and self.host.motion_enabled())
        self._output.addWidget(self.gallery)
        self.live_view = QWidget()
        panes = row(self.live_view)
        self.raw = _LivePreview("正在等待画面…")
        self.live = _LivePreview("正在等待识别结果…")
        for title, preview in (("原画预览", self.raw), ("识别结果", self.live)):
            pane = column()
            pane.addWidget(text_label(title, "section"))
            pane.addWidget(preview, 1)
            panes.addLayout(pane, 1)
        self.raw_hint, self.live_hint = self.raw.hint, self.live.hint
        self._output.addWidget(self.live_view)
        self._view.addWidget(self._output)

        self._details = QWidget()
        details_layout = column(self._details)
        toolbar = row()
        toolbar.addWidget(button("返回识别", lambda: self._view.setCurrentWidget(self._output)))
        self._details_title = text_label(role="section")
        toolbar.addWidget(self._details_title, 1)
        details_layout.addLayout(toolbar)
        self._details_text = QPlainTextEdit()
        self._details_text.setReadOnly(True)
        details_layout.addWidget(self._details_text, 1)
        self._view.addWidget(self._details)
        layout.addWidget(self._view, 1)
        self.task_status = text_label("选择 .pt 模型后即可开始识别。", "muted", wrap=True)
        layout.addWidget(self.task_status)
        self.workspace.addWidget(surface)

    def _build_inspector(self):
        side = QScrollArea()
        side.setFrameShape(QFrame.Shape.NoFrame)
        side.setWidgetResizable(True)
        side.setMinimumWidth(204)
        inspector = card()
        layout = column(inspector, margins=(12, 9, 12, 12))
        title = row()
        title.addWidget(text_label("模型", "section"), 1)
        self.model_details = button("类别详情", self._show_model)
        title.addWidget(self.model_details)
        layout.addLayout(title)
        self.model_caption = text_label("尚未加载", "muted", wrap=True)
        layout.addWidget(self.model_caption)
        layout.addWidget(text_label("推理参数", "section"))
        defaults = RecognitionOptions()
        self.mode = _combo(MODES)
        self.device = _combo(("auto", "cpu", "cuda:0"))
        self.confidence = _decimal(defaults.confidence)
        self.iou = _decimal(defaults.iou)
        self.image_size = _integer(defaults.image_size)
        self.max_detections = _integer(defaults.max_detections)
        self.workers = _integer(defaults.workers, 8)
        entries = (("识别模式", self.mode), ("设备", self.device), ("置信度", self.confidence), ("IoU", self.iou),
                   ("输入尺寸", self.image_size), ("最多目标数", self.max_detections), ("图片线程数", self.workers))
        form = QFormLayout()
        for caption, control in entries:
            form.addRow(caption, control)
        self._parameter_controls = tuple(control for _, control in entries)
        layout.addLayout(form)
        layout.addWidget(text_label("运行统计", "section"))
        self.throughput = _ThroughputTrend()
        layout.addWidget(self.throughput)
        self.metrics_caption = text_label("识别开始后显示统计。", "muted", wrap=True)
        layout.addWidget(self.metrics_caption)
        layout.addStretch(1)
        side.setWidget(inspector)
        self.workspace.addWidget(side)

    def _set_controls(self):
        active = self._job is not None
        self.choose_model.setEnabled(not active)
        self.stop_button.setEnabled(active and not self._job.stop.is_set())
        self.model_details.setEnabled(self.model is not None)
        self.drop_hint.setVisible(not active)
        for control in self.source_buttons:
            control.setEnabled(self.model is not None and not active)
        for control in self._parameter_controls:
            control.setEnabled(not active)

    def _ready(self):
        if self._job is not None or self.host.busy:
            self.host.notice("另一个任务正在运行。")
            return False
        return True

    def _choose_model(self):
        if self._ready():
            directory = str(self.model.path.parent) if self.model else self._media_folder
            path, _ = QFileDialog.getOpenFileName(self, "选择 YOLO 模型", directory, "PyTorch 模型 (*.pt)")
            if path:
                self.set_model(path)

    def _can_drop(self, paths):
        if self.host.busy or self._job is not None or any(not path.is_file() for path in paths):
            return False
        suffixes = {path.suffix.casefold() for path in paths}
        if len(paths) == 1 and suffixes == {".pt"}:
            return True
        return self.model is not None and (suffixes.issubset(IMAGE_EXTENSIONS)
                                           or (len(paths) == 1 and suffixes.issubset(VIDEO_EXTENSIONS)))

    def _drop(self, paths):
        source = paths[0]
        suffix = source.suffix.casefold()
        self._media_folder = str(source.parent)
        if suffix == ".pt":
            self.set_model(source)
        elif suffix in IMAGE_EXTENSIONS:
            self._start("images", paths)
        else:
            self._start("video", source)

    def set_model(self, path):
        if not self._ready():
            return
        path = Path(path)
        if path.suffix.lower() != ".pt":
            self.host.report_error("模型识别需要本地 Ultralytics YOLO .pt 权重。")
            return
        if not self.host.confirm_checkpoint(path):
            return

        def work(progress, stopped):
            if stopped():
                raise Cancelled("模型加载已取消。")
            progress(0, 0, path.name)
            model = RecognitionModel(path)
            if stopped():
                raise Cancelled("模型加载已取消。")
            return model

        if self._start_job(work, self._loaded, LOAD_TITLE):
            self.task_status.setText(f"正在加载 {path.name}…")

    def _loaded(self, model):
        self.model = model
        self.gallery.reset(model.names)
        self._show_gallery()
        self._errors.clear()
        self.throughput.reset()
        self.metrics_caption.setText("识别开始后显示统计。")
        self.model_caption.setText(f"{model.path.name}\n{model.task} · {len(model.names)} 个类别")
        self.task_status.setText("模型已加载。选择图片或实时来源开始识别。")

    def _choose_images(self):
        if self._ready():
            patterns = " ".join(f"*{suffix}" for suffix in IMAGE_EXTENSIONS)
            selected, _ = QFileDialog.getOpenFileNames(self, "选择待识别图片", self._media_folder,
                                                        f"图片 ({patterns});;所有文件 (*)")
            if selected:
                paths = tuple(Path(path) for path in selected)
                self._media_folder = str(paths[0].parent)
                self._start("images", paths)

    def _choose_video(self):
        if self._ready():
            patterns = " ".join(f"*{suffix}" for suffix in VIDEO_EXTENSIONS)
            selected, _ = QFileDialog.getOpenFileName(self, "选择待识别视频", self._media_folder,
                                                       f"视频 ({patterns});;所有文件 (*)")
            if selected:
                source = Path(selected)
                self._media_folder = str(source.parent)
                self._start("video", source)

    def _choose_stream(self):
        if self._ready():
            self.stream_form.show()
            self.stream_value.setFocus()

    def _submit_stream(self):
        try:
            source = validate_stream_url(self.stream_value.text())
        except ValueError as error:
            self.host.report_error(str(error))
        else:
            self._start("stream", source)

    def _read_settings(self):
        return RecognitionOptions(MODES[self.mode.currentText()], self.confidence.value(), self.iou.value(),
                                  self.image_size.value(), self.max_detections.value(),
                                  self.device.currentText(), self.workers.value())

    def _start(self, kind, source):
        if self.model is None or not self._ready():
            return
        try:
            options = self._read_settings()
        except ValueError as error:
            self.host.report_error(str(error))
            return
        model = self.model
        images = kind == "images"

        def work(progress, stopped):
            if images:
                return self._run_images(model, source, options, progress, stopped)
            return self._run_live(model, kind, source, options, progress, stopped)

        def done(run):
            self.task_status.setText(run.summary)
            if run.count == run.failed:
                self.metrics_caption.setText("本次没有可统计的推理结果。")
            if not images:
                self._finish_preview("识别已停止" if run.cancelled else "没有可显示的结果")

        if self._start_job(work, done, f"识别 · {SOURCES[kind]}"):
            self.stream_form.hide()
            self._batch_total = len(source) if images else 0
            self._batch_count = 0
            self._errors.clear()
            self.throughput.reset()
            self.metrics_caption.setText("正在等待识别结果…")
            if images:
                self.gallery.reset(model.names)
                self._show_gallery()
                self.task_status.setText(f"正在识别 0 / {len(source):,} 张图片")
            else:
                self._clear_preview()
                self._output.setCurrentWidget(self.live_view)
                self._view.setCurrentWidget(self._output)
                self.raw_hint.setText("正在等待画面…")
                self.live_hint.setText("正在等待识别结果…")
                self.task_status.setText(f"正在识别 · {SOURCES[kind]}")

    def _run_images(self, model, source, options, progress, stopped):
        metrics = Metrics()
        count = failed = 0
        started = monotonic()
        progress(0, len(source), "正在读取图片…")
        for result in model.batch_images(source, options, stopped):
            while not stopped():
                try:
                    self._results.put(result, timeout=.08)
                    break
                except Full:
                    continue
            else:
                break
            count += 1
            if result.error:
                failed += 1
            else:
                metrics = metrics.record(result, started)
                self._latest_metrics.append(metrics)
            progress(count, len(source), result.path.name)
        return RecognitionRun(count, failed, True, stopped())

    def _run_live(self, model, kind, source, options, progress, stopped):
        metrics = Metrics()
        started = monotonic()
        progress(0, 0, "正在打开来源…")
        for result in model.live_frames(kind, source, options, stopped, preview=self._latest_raw.append):
            metrics = metrics.record(result, started)
            self._latest_frame.append(result.image)
            self._latest_metrics.append(metrics)
            progress(result.index or metrics.count, result.total, f"已识别 {metrics.count:,} 帧")
        return RecognitionRun(metrics.count, 0, False, stopped())

    def _start_job(self, work, done, title):
        def complete(result):
            self._finish_job()
            done(result)
            self._set_controls()

        if not self.host.start_job(title, work, complete, blocking=False):
            return False
        self._job = self.host.jobs.thread
        self._set_controls()
        self._poll_timer.start()
        return True

    def _stop(self):
        if self._job is not None and self._job is self.host.jobs.thread:
            self.host.cancel_job()
            self.task_status.setText("正在停止，等待当前步骤结束…")
            self._set_controls()

    def _poll(self):
        if self._job is not None:
            self._drain()
            if self._job.stop.is_set():
                self._set_controls()

    def _job_settled(self, status, value):
        if self._job is None or status == "success":
            return
        self._finish_job()
        detail = str(value)
        label = "失败" if status == "error" else "已取消"
        if status == "error":
            self._errors.append(detail)
        self.task_status.setText(f"{label} · {detail.splitlines()[0]}" if detail else label)
        if self._output.currentWidget() == self.live_view:
            self._finish_preview(label)
        self._set_controls()

    def _drain(self):
        batch = []
        for _ in range(self._results.maxsize):
            try:
                item = self._results.get_nowait()
            except Empty:
                break
            batch.append(item)
            if item.error:
                self._errors.append(f"{item.path}\n{item.error}")
        if batch:
            self._batch_count += len(batch)
            self.gallery.add_results(batch)
            if not self._job.stop.is_set():
                self.task_status.setText(f"正在识别 {self._batch_count:,} / {self._batch_total:,} 张图片")
        if self._latest_raw:
            self._raw_photo = pil_pixmap(self._latest_raw.pop())
            self.raw.show_frame(self._raw_photo)
        if self._latest_frame:
            self._photo = pil_pixmap(self._latest_frame.pop())
            self.live.show_frame(self._photo)
        if self._latest_metrics:
            stats = self._latest_metrics.pop()
            self.throughput.sample(stats.fps)
            self.metrics_caption.setText(
                f"设备  {stats.device or self.device.currentText()}\n"
                f"推理吞吐  {stats.fps:.1f} FPS\n"
                f"最近 / 平均  {stats.recent:.1f} / {stats.total / stats.count:.1f} ms\n"
                f"最快 / 最慢  {stats.fastest:.1f} / {stats.slowest:.1f} ms\n"
                f"目标  当前 {stats.last_targets:,} · 平均 {stats.targets / stats.count:.1f}\n"
                f"累计目标  {stats.targets:,}"
            )

    def _finish_job(self):
        self._poll_timer.stop()
        self._drain()
        if self._batch_total:
            self.gallery.finish()
        self._batch_total = 0
        self._job = None

    def _show_gallery(self):
        self._clear_preview()
        self._output.setCurrentWidget(self.gallery)
        self._view.setCurrentWidget(self._output)

    def _clear_preview(self):
        self._raw_photo = self._photo = None
        self.raw.show_frame(None)
        self.live.show_frame(None)

    def _finish_preview(self, message):
        if self._raw_photo is None:
            self.raw_hint.setText(message)
        if self._photo is None:
            self.live_hint.setText(message)

    def _show_model(self):
        if self.model is not None:
            classes = "\n".join(f"{index}  {name}" for index, name in self.model.names.items())
            self._show_text("识别模型", f"{self.model.path}\n\n任务  {self.model.task}\n类别  {len(self.model.names)}\n\n{classes}")

    def _show_log(self):
        self._show_text("识别日志", "\n\n".join(self._errors) or "暂无错误记录。")

    def _show_text(self, title, content):
        self._details_title.setText(title)
        self._details_text.setPlainText(content)
        self._view.setCurrentWidget(self._details)
