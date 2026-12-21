"""Run local test sets and inspect detection errors in the application."""

from dataclasses import dataclass, replace
from functools import partial
from itertools import count
from pathlib import Path

from PIL import Image
from PyQt6.QtCore import QItemSelectionModel, QRect, Qt, QTimer, QUrl
from PyQt6.QtGui import QDesktopServices, QKeySequence, QPainter, QPalette, QPen, QShortcut
from PyQt6.QtWidgets import (
    QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QGridLayout, QLineEdit, QSizePolicy,
    QSlider, QSpinBox, QSplitter, QStackedWidget, QWidget,
)

from ..data import Sample, file_digest, scan_dataset
from ..evaluation import EvaluationOptions, EvaluationResult, evaluate_dataset, verify_comparable
from ..evaluation_report import comparison_image, export_evaluation, export_model_comparison
from ..inference import read_sample_image
from ..state import Project, load_negatives
from .common import Page, button, card, column, row, table, text_label
from .media_drop import LocalFileDrop
from .motion import AnimatedStack
from .recognition_results import pil_pixmap


_MATCHING = {"按名称": "name", "按编号": "id"}
_FILTERS = ("全部图片", "有误检", "有漏检", "已跳过")
_EMPTY_PREVIEW = "运行测试后可逐张查看四宫格。"


@dataclass(frozen=True)
class EvaluationSession:
    runs: tuple[EvaluationResult, ...]
    samples: tuple[Sample, ...]


class _WipePreview(QWidget):
    def __init__(self, slider):
        super().__init__()
        self.slider = slider
        self._layers = None
        self._dragging = False
        self.setCursor(Qt.CursorShape.SizeHorCursor)
        self.setAccessibleName("模型 A 与模型 B 滑动对比")
        slider.valueChanged.connect(lambda _value: self.update())

    def set_layers(self, first, second):
        self._layers = first, second
        self.update()

    def clear(self):
        self._layers = None

    def _set_from_pointer(self, event):
        self.slider.setValue(round(100 * event.position().x() / max(1, self.width())))

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self._layers is not None:
            self._dragging = True
            self.slider.setFocus(Qt.FocusReason.MouseFocusReason)
            self._set_from_pointer(event)
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._dragging:
            self._set_from_pointer(event)
            event.accept()
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        self._dragging = False
        super().mouseReleaseEvent(event)

    def paintEvent(self, event):
        super().paintEvent(event)
        if self._layers is None:
            return
        first, second = self._layers
        painter = QPainter(self)
        width = self.width()
        divide = round(width * self.slider.value() / 100)
        painter.drawPixmap(self.rect(), second)
        painter.save()
        painter.setClipRect(QRect(0, 0, divide, self.height()))
        painter.drawPixmap(self.rect(), first)
        painter.restore()
        if 0 < divide < width:
            emphasis = self.palette().color(QPalette.ColorRole.Highlight)
            painter.setPen(QPen(self.palette().color(QPalette.ColorRole.HighlightedText), 4))
            painter.drawLine(divide, 0, divide, self.height())
            painter.setPen(QPen(emphasis, 2))
            painter.drawLine(divide, 0, divide, self.height())


class _ComparisonPreview(QWidget):
    def __init__(self):
        super().__init__()
        self.item = self.result = self._image = None
        self.compare = None
        self.message = _EMPTY_PREVIEW
        self.picture = text_label(self.message, "muted", wrap=True)
        self.picture.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.picture.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, 100)
        self.slider.setValue(50)
        self.slider.setSingleStep(2)
        self.slider.setAccessibleName("显示左侧模型 A 的比例")
        self.wipe = _WipePreview(self.slider)
        self.control = QWidget()
        slider_bar = row(self.control)
        slider_bar.addWidget(text_label("模型 A", "caption"))
        slider_bar.addWidget(self.slider, 1)
        slider_bar.addWidget(text_label("模型 B", "caption"))
        layout = column(self, spacing=4)
        layout.addWidget(self.picture, 1)
        layout.addWidget(self.wipe, 1)
        layout.addWidget(self.control)
        self.wipe.hide()
        self.control.hide()
        self._timer = QTimer(self, interval=50, singleShot=True)
        self._timer.timeout.connect(self._draw)

    def show_result(self, item, result, message="", *, compare=None):
        if item is self.item and result is self.result and message == self.message and compare is self.compare:
            return
        same_sample = item is not None and self.item is not None and (
            item.sample.image_path, item.sample.image_signature
        ) == (self.item.sample.image_path, self.item.sample.image_signature)
        if self._image is not None and not same_sample:
            self._image.close()
            self._image = None
        self.item, self.result, self.message = item, result, message
        self.compare = compare
        if item is not None and self._image is None:
            try:
                with read_sample_image(item.sample) as original:
                    original.thumbnail((1440, 960), Image.Resampling.LANCZOS)
                    self._image = original.copy()
            except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as error:
                self.message = f"无法预览图片。{error}"
        comparing = self._image is not None and compare is not None
        self.wipe.setVisible(comparing)
        self.control.setVisible(comparing)
        self.picture.setVisible(not comparing)
        if not comparing:
            self.wipe.clear()
        self._draw()
        self.redraw()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.redraw()

    def redraw(self):
        self._timer.start()

    def _draw(self):
        if self._image is None:
            self.picture.setText(self.message)
            return
        target = self.wipe if self.compare is not None else self.picture
        if target.width() < 120 or target.height() < 100:
            return
        dark = self.palette().color(QPalette.ColorRole.Window).lightness() < 128
        size = target.width(), target.height()
        if self.compare is not None:
            model_a, model_b = self.compare
            with comparison_image(self._image, *model_a, size=size, dark=dark) as left, \
                    comparison_image(self._image, *model_b, size=size, dark=dark) as right:
                self.wipe.set_layers(pil_pixmap(left), pil_pixmap(right))
        else:
            with comparison_image(self._image, self.item, self.result, size=size, dark=dark) as board:
                self.picture.setPixmap(pil_pixmap(board))


class EvaluationPage(Page):
    def __init__(self, host):
        super().__init__("测试集评估")
        self.host = host
        self.dataset = self.result = self.report_path = None
        self._runs = ()
        self._comparison_samples = ()
        self._result_project = None
        self._source = None
        self._current_project = None
        self._use_folder = False
        self._images = {}
        self._skipped = {}
        self._review_samples = {}
        self._row_keys = []
        self._enlarged = False
        self._restored_settings = False

        self.metrics_button = button("类别指标…", self._show_metrics)
        self.settings_button = button("隐藏配置", self._toggle_settings)
        self.export_button = button("导出结果…", self.export)
        self.run_button = button("运行测试", self.run, "primary")
        for control in (self.metrics_button, self.settings_button, self.export_button, self.run_button):
            self.header.addWidget(control)
        for control in (self.metrics_button, self.export_button, self.run_button):
            control.setEnabled(False)

        self._build_settings()
        self._build_summary()
        self._workspace = AnimatedStack(motion_enabled=lambda: not self.host.busy and self.host.motion_enabled())
        self._build_results()
        self._build_metrics()
        self.body.addWidget(self._workspace, 1)
        self._return_to_results()

    @staticmethod
    def _readonly(value=""):
        field = QLineEdit(value)
        field.setReadOnly(True)
        return field

    @staticmethod
    def _threshold(minimum, value):
        field = QDoubleSpinBox()
        field.setRange(minimum, 1)
        field.setSingleStep(.05)
        field.setValue(value)
        return field

    def _build_settings(self):
        self.settings = LocalFileDrop(self._can_drop, self._drop)
        settings = QGridLayout(self.settings)
        settings.setColumnStretch(1, 1)
        self.source_value = self._readonly("未选择测试数据")
        self.model_value = self._readonly()
        self.comparison_model = self._readonly()
        for index, (title, field) in enumerate((("测试数据", self.source_value), ("检测模型", self.model_value),
                                                ("对比模型（可选）", self.comparison_model))):
            name = text_label(title)
            name.setBuddy(field)
            settings.addWidget(name, index, 0)
            settings.addWidget(field, index, 1)
        self.source_button = button("选择测试集文件夹…", self._choose_folder)
        self.yaml_button = button("选择 YAML…", self.choose_yaml)
        settings.addWidget(self.source_button, 0, 2)
        settings.addWidget(self.yaml_button, 0, 3)
        settings.addWidget(button("导入 PT / ONNX…", self._choose_model), 1, 2, 1, 2)
        settings.addWidget(button("选择对比模型…", lambda: self._choose_model(comparison=True)), 2, 2)
        settings.addWidget(button("清除", lambda: self.set_comparison_model(None)), 2, 3)

        thresholds = row()
        matching = row()
        self.confidence = self._threshold(0, .25)
        self.match_iou = self._threshold(.01, .5)
        self.image_size = QSpinBox()
        self.image_size.setRange(32, 4096)
        self.image_size.setSingleStep(32)
        self.image_size.setValue(640)
        self.match_by = QComboBox()
        self.match_by.addItems(_MATCHING)
        for title, field in (("置信度", self.confidence), ("匹配 IoU", self.match_iou), ("输入尺寸", self.image_size)):
            name = text_label(title)
            name.setBuddy(field)
            thresholds.addWidget(name)
            thresholds.addWidget(field)
        thresholds.addStretch(1)
        class_label = text_label("类别匹配")
        class_label.setBuddy(self.match_by)
        matching.addWidget(class_label)
        matching.addWidget(self.match_by)
        self.missing_as_negative = QCheckBox("缺失标签计为负样本")
        matching.addWidget(self.missing_as_negative)
        matching.addStretch(1)
        settings.addLayout(thresholds, 3, 0, 1, 4)
        settings.addLayout(matching, 4, 0, 1, 4)
        settings.addWidget(text_label("可拖入测试集目录、YAML 或检测模型", "caption"), 5, 0, 1, 4)
        self.body.addWidget(self.settings)

    def _build_summary(self):
        self.summary = card()
        summary = row(self.summary, margins=(10, 6, 10, 6), spacing=8)
        self.figures = []
        for caption in ("已评估", "正确检出 TP", "误检 FP", "漏检 FN", "查准率", "召回率", "跳过", "mAP50", "mAP50–95"):
            metric = column(spacing=1)
            metric.addWidget(text_label(caption, "muted"))
            figure = text_label("—", "section")
            metric.addWidget(figure)
            self.figures.append(figure)
            summary.addLayout(metric, 1)
        self.body.addWidget(self.summary)
        self.summary.hide()

    def _build_results(self):
        self._results_workspace = QSplitter(Qt.Orientation.Horizontal)
        self._results_workspace.setChildrenCollapsible(False)
        self._workspace.addWidget(self._results_workspace)

        self._listing = card()
        listing = column(self._listing, margins=(8, 8, 8, 8))
        toolbar = row()
        toolbar.addWidget(text_label("测试图片", "section"), 1)
        self.filter = QComboBox()
        self.filter.addItems(_FILTERS)
        self.filter.setEnabled(False)
        self.filter.currentIndexChanged.connect(self._show_rows)
        toolbar.addWidget(self.filter)
        listing.addLayout(toolbar)
        self.table, self._model = table(("图片", "误检", "漏检"))
        self.table.setColumnWidth(1, 48)
        self.table.setColumnWidth(2, 48)
        self.table.selectionModel().currentRowChanged.connect(self._show_selection)
        self._empty_panel = QWidget()
        empty = column(self._empty_panel)
        empty.addStretch(1)
        self._list_empty = text_label("暂无测试结果", "muted", wrap=True)
        self._list_empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty.addWidget(self._list_empty)
        self._reset_empty = button("显示全部图片", lambda: self.filter.setCurrentIndex(0))
        self._reset_empty.hide()
        empty.addWidget(self._reset_empty, 0, Qt.AlignmentFlag.AlignHCenter)
        empty.addStretch(1)
        self._rows_view = QStackedWidget()
        self._rows_view.addWidget(self._empty_panel)
        self._rows_view.addWidget(self.table)
        listing.addWidget(self._rows_view, 1)
        self.context = text_label(role="muted", wrap=True)
        listing.addWidget(self.context)
        self._results_workspace.addWidget(self._listing)

        stage = card()
        stage_layout = column(stage, margins=(8, 8, 8, 8))
        preview_header = row()
        self.preview_title = text_label("四宫格预览", "section")
        self.preview_title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        preview_header.addWidget(self.preview_title, 1)
        self.run_choice = QComboBox()
        self.run_choice.addItems(("模型 A", "模型 B"))
        self.run_choice.currentTextChanged.connect(self._select_run)
        preview_header.addWidget(self.run_choice)
        self.run_choice.hide()
        self.open_button = button("打开报告目录", self._open_report)
        preview_header.addWidget(self.open_button)
        self.open_button.hide()
        self.edit_button = button("去标注", self._edit_sample)
        self.enlarge_button = button("放大预览", self._enlarge)
        for control in (self.edit_button, self.enlarge_button):
            control.setEnabled(False)
            preview_header.addWidget(control)
        stage_layout.addLayout(preview_header)
        self.preview = _ComparisonPreview()
        stage_layout.addWidget(self.preview, 1)
        self.wipe_button = button("滑动对比 A / B", self._show_selection, "flat")
        self.wipe_button.setCheckable(True)
        self.wipe_button.hide()
        stage_layout.addWidget(self.wipe_button, 0, Qt.AlignmentFlag.AlignRight)
        self._results_workspace.addWidget(stage)
        self._results_workspace.setStretchFactor(1, 1)
        self._results_workspace.setSizes([255, 650])

    def _build_metrics(self):
        self._metrics = card()
        self._metrics_layout = column(self._metrics, margins=(10, 10, 10, 10))
        toolbar = row()
        toolbar.addWidget(button("返回测试结果", self._return_to_results))
        self._metrics_title = text_label(role="section")
        toolbar.addWidget(self._metrics_title, 1)
        self._metrics_layout.addLayout(toolbar)
        self._metrics_caption = text_label(role="muted", wrap=True)
        self._metrics_layout.addWidget(self._metrics_caption)
        self._metrics_table = None
        self._workspace.addWidget(self._metrics)

        escape = QShortcut(QKeySequence("Escape"), self)
        escape.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        escape.activated.connect(self._return_to_results)

    def _toggle_settings(self):
        if self._enlarged:
            self._enlarge()
            self._show_settings(True)
        else:
            self._show_settings(self.settings.isHidden())

    def _show_settings(self, visible):
        self.settings.setVisible(visible)
        self.settings_button.setText("隐藏配置" if visible else "显示配置")

    def choose_yaml(self):
        path, _ = QFileDialog.getOpenFileName(self, "选择包含 test 划分的 YOLO 配置", "", "YOLO YAML (*.yaml *.yml)")
        if path:
            self.set_source(path)

    def _choose_folder(self):
        path = QFileDialog.getExistingDirectory(self, "选择含 images、labels 和 classes.txt 的测试集文件夹")
        if path:
            self.set_source(path, use_folder=True)

    def _can_drop(self, paths):
        if self.host.busy or len(paths) != 1:
            return False
        path, = paths
        return path.is_dir() or (path.is_file() and path.suffix.casefold() in {".yaml", ".yml", ".pt", ".onnx"})

    def _drop(self, paths):
        path, = paths
        if path.is_dir():
            self.set_source(path, use_folder=True)
        elif path.suffix.casefold() in {".yaml", ".yml"}:
            self.set_source(path)
        else:
            self.set_model(path)

    def _choose_model(self, *, comparison=False):
        path, _ = QFileDialog.getOpenFileName(self, "选择用于评估的本地检测模型", "", "检测模型 (*.pt *.onnx)")
        if path and comparison:
            self.set_comparison_model(path)
        elif path:
            self.set_model(path)

    def set_comparison_model(self, path):
        value = str(path) if path else ""
        if value != self.comparison_model.text():
            self._clear_result()
            self.comparison_model.setText(value)

    def set_dataset(self, dataset):
        previous = self._current_project
        self._current_project = self.host.project
        self.dataset = dataset
        if self._source is None:
            if previous != self._current_project:
                self._clear_result()
            self.set_source(None)

    def set_source(self, path, *, use_folder=False):
        source = Path(path) if path else None
        if (source, use_folder) != (self._source, self._use_folder):
            self._clear_result()
        self._source = source
        self._use_folder = use_folder
        source = self._source or (self.dataset.source if self.dataset is not None else None)
        self.source_value.setText(str(source) if source else "未选择测试数据")
        self._update_run_button()

    def set_model(self, path):
        value = str(path)
        if value != self.model_value.text():
            self._clear_result()
            self.model_value.setText(value)
        self._update_run_button()

    def _update_run_button(self):
        ready = (self._source is not None or self.dataset is not None) and bool(self.model_value.text())
        self.run_button.setEnabled(ready)

    def _clear_result(self):
        self._return_to_results()
        self._show_settings(True)
        if self.result is None:
            return
        self.result = self.report_path = None
        self._runs = ()
        self._comparison_samples = ()
        self._result_project = None
        self._images.clear()
        self._skipped.clear()
        self._review_samples.clear()
        self.summary.hide()
        self.open_button.hide()
        self.run_choice.hide()
        self.wipe_button.setChecked(False)
        self.wipe_button.hide()
        self.export_button.setEnabled(False)
        self.metrics_button.setEnabled(False)
        self.metrics_button.setText("类别指标…")
        self.edit_button.setEnabled(False)
        self.enlarge_button.setEnabled(False)
        self.filter.setCurrentIndex(0)
        self.filter.setEnabled(False)
        self._row_keys.clear()
        self._model.set_rows(())
        self._list_empty.setText("暂无测试结果")
        self._reset_empty.hide()
        self._rows_view.setCurrentWidget(self._empty_panel)
        self.context.clear()
        self.preview_title.setText("四宫格预览")
        self.preview.show_result(None, None, _EMPTY_PREVIEW)

    def run(self):
        if not self.run_button.isEnabled():
            return
        if self.host.busy:
            self.host.notice("另一个任务正在运行。")
            return
        options = EvaluationOptions(
            Path(self.model_value.text()), confidence=self.confidence.value(), match_iou=self.match_iou.value(),
            image_size=self.image_size.value(), class_matching=_MATCHING[self.match_by.currentText()],
            missing_as_negative=self.missing_as_negative.isChecked(),
        )
        comparison = self.comparison_model.text()
        models = (options.model, Path(comparison)) if comparison else (options.model,)
        if len(models) == 2 and models[0].resolve() == models[1].resolve():
            self.host.report_error("请选择两个不同的模型文件。")
            return
        for model in models:
            if model.suffix.casefold() == ".pt" and not self.host.confirm_checkpoint(model):
                return
        project = Project(self._source) if self._source is not None else self._current_project
        if project is None:
            return
        standalone = self._use_folder
        states = self.host.state_root / "projects"

        def work(progress, cancelled):
            progress(0, 0, "读取测试集路径")
            dataset = scan_dataset(project.source, **project.scan_options(), negatives=load_negatives(project.state_dir(states)),
                                   only_split=None if standalone else "test", progress=progress, cancelled=cancelled)
            runs = tuple(evaluate_dataset(dataset, replace(options, model=model), standalone=standalone,
                                          progress=progress, cancelled=cancelled) for model in models)
            if len(runs) == 2:
                verify_comparable(*runs)
            return EvaluationSession(runs, dataset.samples)

        def finish(session):
            self._runs = session.runs
            self._comparison_samples = tuple({image.sample.key: image for image in run.images} for run in session.runs)
            self._result_project = project
            self._review_samples = {sample.key: sample for sample in session.samples}
            self.report_path = None
            self.open_button.hide()
            self.run_choice.blockSignals(True)
            self.run_choice.setCurrentIndex(0)
            self.run_choice.setVisible(len(self._runs) == 2)
            self.run_choice.blockSignals(False)
            self._return_to_results()
            self._show_result(self._runs[0])
            self.host.notice(f"测试完成 · 已评估 {len(self._images):,} 张 · 跳过 {len(self._skipped):,} 张")

        self.host.start_job("运行测试集评估", work, finish, notify=True)

    def _show_result(self, result, filter_index=0, key=None):
        self.result = result
        self._images = {item.sample.key: item for item in result.images}
        self._skipped = dict(result.skipped)
        counts = result.counts
        stats = (f"{len(self._images):,}", f"{counts.tp:,}", f"{counts.fp:,}", f"{counts.fn:,}",
                 self._percent(counts.precision), self._percent(counts.recall), f"{len(self._skipped):,}",
                 self._percent(result.map50), self._percent(result.map50_95))
        for field, value in zip(self.figures, stats):
            field.setText(value)
        self.summary.show()
        self.export_button.setEnabled(True)
        self.metrics_button.setEnabled(True)
        self.metrics_button.setText("模型对比…" if len(self._runs) == 2 else "类别指标…")
        self.filter.setEnabled(True)
        self.filter.blockSignals(True)
        self.filter.setCurrentIndex(filter_index)
        self.filter.blockSignals(False)
        options = result.options
        context = (f"{result.root.name or result.source.name} · {options.model.name}\n"
                   f"置信度 {options.confidence:g} · 匹配 IoU {options.match_iou:g}")
        unmapped = len(result.classes) - len({target for _, target in result.class_mapping})
        if result.images and unmapped:
            context += f"\n{unmapped:,} 个标注类别未匹配"
        self.context.setText(context)
        self._show_settings(False)
        self._show_rows(keep_key=key)

    @staticmethod
    def _percent(value):
        return "—" if value is None else f"{value:.1%}"

    def _select_run(self, choice):
        if len(self._runs) == 2:
            self._show_result(self._runs[choice == "模型 B"], self.filter.currentIndex(), self._selected_key())

    def _show_metrics(self):
        if not self._runs:
            return
        if self._workspace.currentWidget() == self._metrics:
            self._return_to_results()
            return
        comparing = len(self._runs) == 2
        self._metrics_title.setText("同一测试集模型对比" if comparing else "测试集类别指标")
        prefixes = ("A", "B") if comparing else ("",)
        labels = []
        for prefix, run in zip(prefixes, self._runs, strict=True):
            identity = f"{prefix} · " if prefix else ""
            labels.append(f"{identity}{run.options.model.name} · mAP50 {self._percent(run.map50)} · "
                          f"mAP50–95 {self._percent(run.map50_95)}")
        self._metrics_caption.setText("\n".join(labels))
        columns = ("TP / FP / FN", "查准率", "召回率", "AP50", "AP50–95")
        headings = ("类别",) + tuple(f"{prefix} {caption}".strip() for prefix in prefixes for caption in columns)
        if self._metrics_table is not None:
            self._metrics_layout.removeWidget(self._metrics_table)
            self._metrics_table.deleteLater()
        self._metrics_table, metrics_model = table(headings)
        self._metrics_layout.addWidget(self._metrics_table, 1)
        rows = []
        for index, name in enumerate(self._runs[0].classes):
            values = [name]
            for run in self._runs:
                metric = run.class_metrics[index]
                values.extend((" / ".join(map(str, metric.counts)), self._percent(metric.counts.precision),
                               self._percent(metric.counts.recall), self._percent(metric.ap50),
                               self._percent(metric.ap50_95)))
            rows.append(values)
        metrics_model.set_rows(rows)
        self._workspace.setCurrentWidget(self._metrics)

    def _show_rows(self, *_, keep_key=None):
        if self.result is None:
            return
        selected = self.filter.currentIndex()
        available = []
        for key, item in self._images.items():
            if selected == 3 or (selected == 1 and not item.false_positives) or (selected == 2 and not item.false_negatives):
                continue
            available.append((key, len(item.false_positives), len(item.false_negatives)))
        if selected in (0, 3):
            available.extend((key, "—", "—") for key in self._skipped)
        selection = self.table.selectionModel()
        selection.blockSignals(True)
        self._row_keys = [key for key, _, _ in available]
        self._model.set_rows(available)
        if self._row_keys:
            index = self._row_keys.index(keep_key) if keep_key in self._row_keys else 0
            selection.setCurrentIndex(self._model.index(index, 0),
                                      QItemSelectionModel.SelectionFlag.ClearAndSelect | QItemSelectionModel.SelectionFlag.Rows)
        selection.blockSignals(False)
        self._list_empty.setText("没有符合筛选条件的图片")
        self._reset_empty.setVisible(not available and selected != 0)
        self._rows_view.setCurrentWidget(self.table if available else self._empty_panel)
        self._show_selection()

    def _selected_key(self):
        index = self.table.currentIndex()
        return self._row_keys[index.row()] if index.isValid() and index.row() < len(self._row_keys) else ""

    def _show_selection(self, *_):
        if self.result is None:
            return
        key = self._selected_key()
        item = self._images.get(key)
        self.preview_title.setText(key or "四宫格预览")
        self.preview_title.setToolTip(key)
        self.enlarge_button.setEnabled(item is not None or self._enlarged)
        sample = self._review_samples.get(key)
        self.edit_button.setEnabled(bool(sample and sample.image_size))
        message = "" if item else self._skipped.get(key, "选择图片查看评估结果。")
        comparison = len(self._comparison_samples) == 2 and all(key in run for run in self._comparison_samples)
        self.wipe_button.setVisible(comparison)
        if not comparison:
            self.wipe_button.setChecked(False)
        models = tuple((images[key], run) for images, run in zip(self._comparison_samples, self._runs)) \
            if comparison and self.wipe_button.isChecked() else None
        self.preview.show_result(item, self.result, message, compare=models)

    def _edit_sample(self):
        sample = self._review_samples.get(self._selected_key())
        if sample and self._result_project is not None:
            self.host.annotate_evaluation_sample(self._result_project, sample, self.result.classes,
                                                 standalone=self._use_folder)

    def return_from_annotation(self):
        sample = self._review_samples.get(self._selected_key())
        if sample is None:
            return
        try:
            changed = file_digest(sample.label_path) != sample.label_digest
        except OSError:
            changed = True
        if changed:
            self.host.notice("标签已修改。当前显示上次评估结果，重新运行可更新指标。")

    def _enlarge(self):
        if self._enlarged:
            self._enlarged = False
            self._listing.show()
            self.summary.setVisible(self.result is not None)
            self._show_settings(self._restored_settings)
            self.enlarge_button.setText("放大预览")
        elif self.preview.item is not None:
            self._enlarged = True
            self._restored_settings = not self.settings.isHidden()
            self._show_settings(False)
            self.summary.hide()
            self._listing.hide()
            self.enlarge_button.setText("还原预览")

    def _return_to_results(self):
        self._workspace.setCurrentWidget(self._results_workspace)
        if self._enlarged:
            self._enlarge()

    def apply_preferences(self):
        self.preview.redraw()

    def export(self):
        if self.result is None or self.host.busy:
            return
        result, runs = self.result, self._runs
        folder = QFileDialog.getExistingDirectory(self, "选择评估报告保存位置", str(result.root.parent))
        if not folder:
            return
        parent = Path(folder)
        destination = parent / "boxlens-test-results"
        for suffix in count(2):
            if not destination.exists() and not destination.is_symlink():
                break
            destination = parent / f"boxlens-test-results-{suffix}"

        def finish(path):
            self.report_path = path
            self.open_button.show()
            self.host.notice(f"评估报告已保存到 {path}")

        save = (partial(export_model_comparison, runs, destination) if len(runs) == 2
                else partial(export_evaluation, result, destination))
        self.host.start_job("导出测试结果", lambda progress, cancelled: save(progress=progress, cancelled=cancelled),
                            finish, notify=True)

    def _open_report(self):
        if self.report_path is not None and not QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.report_path))):
            self.host.report_error(f"无法打开评估报告目录：{self.report_path}")
