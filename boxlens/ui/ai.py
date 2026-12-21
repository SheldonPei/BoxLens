"""Local model selection, candidate inspection, and explicit AI label plans."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from PyQt6.QtCore import QSignalBlocker, Qt
from PyQt6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog, QFormLayout,
    QHeaderView, QLineEdit, QScrollArea, QSpinBox, QTableWidget, QTableWidgetItem, QWidget,
)

from ..inference import map_predictions, predict_dataset, propose_mapping
from ..operations import plan_predictions
from .annotation import DockWorkspace
from .canvas import Canvas
from .common import Page, button, card, checkbox, column, row, table, text_label
from .media_drop import LocalFileDrop
from .motion import AnimatedStack
from .selection import FileSelectionDialog


class MappingDialog(QDialog):
    def __init__(self, parent, model_classes, dataset_classes, mapping):
        super().__init__(parent)
        self.setWindowTitle("模型类别映射")
        self.resize(585, 425)
        layout = column(self, margins=(16, 14, 16, 12), spacing=10)
        layout.addWidget(text_label("选择每个模型类别应写入的数据集类别。选择“跳过”可排除该类别。", "muted", wrap=True))
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        form_widget = QWidget()
        form = QFormLayout(form_widget)
        self.fields = {}
        for index, name in enumerate(model_classes):
            combo = QComboBox()
            combo.addItem("跳过", None)
            for class_id, target in enumerate(dataset_classes):
                combo.addItem(f"{class_id} · {target}", class_id)
            if index in mapping:
                combo.setCurrentIndex(combo.findData(mapping[index]))
            form.addRow(f"{index} · {name}", combo)
            self.fields[index] = combo
        scroll.setWidget(form_widget)
        layout.addWidget(scroll, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("应用映射")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def mapping(self):
        return {class_id: combo.currentData() for class_id, combo in self.fields.items() if combo.currentData() is not None}


class AIPage(Page):
    def __init__(self, host):
        super().__init__("AI 标注")
        self.host = host
        self.dataset = None
        self.result = None
        self.mapping = {}
        self.selected_files = ()
        self.result_files = None
        self.visible_predictions = ()
        self.current_item = None
        self._generation = 0
        self.predict_button = button("运行预测", self.predict, "primary")
        panels = button("面板")
        self.header.addWidget(panels)
        self.header.addWidget(self.predict_button)
        self.model_file = QLineEdit()
        self.model_file.setReadOnly(True)
        self.model_file.setPlaceholderText("选择本地 YOLO Detection 模型（.pt 或 .onnx）")
        self.model_file.setAccessibleName("本地模型路径")
        self.model_file.textChanged.connect(self._reset)
        controls = LocalFileDrop(
            lambda paths: not self.host.busy and len(paths) == 1 and
            paths[0].is_file() and paths[0].suffix.casefold() in {".pt", ".onnx"},
            lambda paths: self.set_model(paths[0]),
        )
        config = column(controls, margins=(14, 10, 14, 10))
        self.model_file.setPlaceholderText("选择或拖入本地 YOLO 模型（.pt / .onnx）")
        model_line = row()
        model_line.addWidget(self.model_file, 1)
        model_line.addWidget(button("导入模型…", self.choose_model))
        self.image_size = QSpinBox()
        self.image_size.setRange(32, 2048)
        self.image_size.setSingleStep(32)
        self.image_size.setValue(640)
        self.image_size.setAccessibleName("推理尺寸")
        self.image_size.valueChanged.connect(self._reset)
        model_line.addWidget(text_label("推理尺寸"))
        model_line.addWidget(self.image_size)
        config.addLayout(model_line)

        options = row()
        self.scope = QComboBox()
        self.scope.setAccessibleName("预测数据范围")
        self.scope.addItem("待标注图片", "unlabeled")
        self.scope.addItem("标注页当前筛选", "filter")
        self.scope.addItem("整个数据集", "all")
        self.scope.addItem("自选文件", "selected")
        self.scope.currentIndexChanged.connect(self._reset)
        self.select_files = button("选择图片…", self.choose_files)
        options.addWidget(text_label("范围"))
        options.addWidget(self.scope)
        options.addWidget(self.select_files)
        options.addStretch()
        self.confidence = self._score("最低置信度", .25)
        self.iou = self._score("NMS IoU", .70)
        for name, control in (("置信度", self.confidence), ("NMS IoU", self.iou)):
            options.addWidget(text_label(name))
            options.addWidget(control)
        config.addLayout(options)
        self.body.addWidget(controls)

        review = row()
        self.caption = text_label("", "muted", wrap=True)
        review.addWidget(self.caption, 1)
        self.mapping_button = button("类别映射…", self.edit_mapping)
        self.skipped_button = button("跳过详情", self.show_skipped)
        self.skipped_button.setCheckable(True)
        self.preview_button = button("预览写入…", self.prepare, "primary")
        review.addWidget(self.mapping_button)
        review.addWidget(self.skipped_button)
        review.addWidget(self.preview_button)
        self.body.addLayout(review)

        self.workspace = DockWorkspace(host, "ai_layout")
        sample_panel = QWidget()
        sample_layout = column(sample_panel, margins=(8, 8, 8, 8))
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索预测图片")
        self.search.setAccessibleName("搜索预测图片")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._filter_results)
        sample_layout.addWidget(self.search)
        self.result_state = QComboBox()
        self.result_state.setAccessibleName("筛选候选框状态")
        self.result_state.addItem("全部预测", None)
        self.result_state.addItem("有候选框", "found")
        self.result_state.addItem("无候选框", "empty")
        self.result_state.currentIndexChanged.connect(self._filter_results)
        sample_layout.addWidget(self.result_state)
        self.samples, self.sample_model = table(("预测图片", "候选框"))
        self.samples.setColumnWidth(1, 68)
        self.samples.selectionModel().currentChanged.connect(self._sample_selected)
        sample_layout.addWidget(self.samples, 1)
        result_summary = row()
        self.result_count = text_label("", "caption", wrap=True)
        self.clear_filters = button("清除", self._clear_filters, "flat")
        result_summary.addWidget(self.result_count, 1)
        result_summary.addWidget(self.clear_filters)
        sample_layout.addLayout(result_summary)
        self.canvas = Canvas(read_only=True)
        self.workspace.setCentralWidget(self.canvas)
        self.workspace.add_panel("samples", "预测图片", sample_panel, Qt.DockWidgetArea.LeftDockWidgetArea, 232)
        candidates = card()
        candidates.setMinimumWidth(166)
        candidate_layout = column(candidates, margins=(8, 8, 8, 8), spacing=6)
        self.candidate_table = QTableWidget(0, 2)
        self.candidate_table.setHorizontalHeaderLabels(["采用 · 类别", "置信度"])
        self.candidate_table.setAccessibleName("当前图片的候选框")
        self.candidate_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.candidate_table.verticalHeader().hide()
        self.candidate_table.verticalHeader().setDefaultSectionSize(30)
        self.candidate_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.candidate_table.setColumnWidth(1, 68)
        self.candidate_table.itemChanged.connect(self._choose_candidate)
        candidate_layout.addWidget(self.candidate_table, 1)
        candidate_summary = row()
        self.accepted_candidates = text_label("", "caption", wrap=True)
        self.restore_candidates = button("恢复排除项", self._restore_candidates, "flat")
        candidate_summary.addWidget(self.accepted_candidates, 1)
        candidate_summary.addWidget(self.restore_candidates)
        candidate_layout.addLayout(candidate_summary)
        self.workspace.add_panel("candidates", "候选框", candidates, Qt.DockWidgetArea.RightDockWidgetArea, 213)
        panels.setMenu(self.workspace.panel_menu(panels))
        self.skipped_view, self.skipped_model = table(("图片", "跳过原因"), stretch=1)
        self.skipped_view.setColumnWidth(0, 270)
        self.review_stack = AnimatedStack(motion_enabled=host.motion_enabled)
        self.review_stack.addWidget(self.workspace)
        self.review_stack.addWidget(self.skipped_view)
        self.body.addWidget(self.review_stack, 1)
        apply_options = row()
        self.append = checkbox("追加到已有标注")
        self.append.setToolTip("保留人工框，按同类别重叠阈值过滤重复候选。")
        self.one = checkbox("仅当前图片")
        self.choose_results = button("选择写入图片…", self.choose_result_files)
        self.show_manual = checkbox("显示现有标注", True)
        self.show_manual.toggled.connect(self._draw_existing)
        apply_options.addWidget(self.append)
        apply_options.addWidget(self.one)
        apply_options.addWidget(self.choose_results)
        apply_options.addStretch()
        apply_options.addWidget(self.show_manual)
        apply_options.addWidget(button("适应窗口", self.canvas.fit))
        self.body.addLayout(apply_options)
        self.apply_preferences()
        self._reset()

    def _score(self, title, default):
        field = QDoubleSpinBox()
        field.setRange(.01, 1.0)
        field.setSingleStep(.05)
        field.setDecimals(2)
        field.setValue(default)
        field.setAccessibleName(title)
        field.valueChanged.connect(self._reset)
        return field

    def set_dataset(self, dataset):
        if self.dataset is None or dataset is None or self.dataset.source != dataset.source:
            self.selected_files = ()
        else:
            selected = set(self.selected_files)
            self.selected_files = tuple(sample.key for sample in dataset.samples if sample.key in selected)
        self.dataset = dataset
        self._reset()

    def apply_preferences(self):
        self.canvas.apply_settings(self.host.settings)

    def reset_layout(self):
        self.workspace.reset_layout()

    def _reset(self, *_):
        self._generation += 1
        self.result = None
        self.result_files = None
        self.mapping = {}
        self.rejected = {}
        self.visible_predictions = ()
        self.search.clear()
        self.search.setEnabled(False)
        self.result_state.setCurrentIndex(0)
        self.result_state.setEnabled(False)
        self.result_count.clear()
        self.clear_filters.hide()
        self.sample_model.set_rows([])
        self.skipped_model.set_rows([])
        self.skipped_button.setChecked(False)
        self.show_skipped(False)
        self.skipped_button.setEnabled(False)
        self._display_item(None, "运行预测后可复核候选框。" if self.dataset else "打开数据集后可运行本地模型。")
        self.mapping_button.setEnabled(False)
        self.preview_button.setEnabled(False)
        self.choose_results.setEnabled(False)
        self.choose_results.setText("选择写入图片…")
        self.select_files.setEnabled(self.dataset is not None)
        self.select_files.setText(f"选择图片（{len(self.selected_files):,}）…" if self.selected_files else "选择图片…")
        self.predict_button.setEnabled(self.dataset is not None and bool(self.model_file.text()) and
                                       (self.scope.currentData() != "selected" or bool(self.selected_files)))
        if not self.dataset:
            self.caption.setText("打开数据集后可运行本地模型。")
        else:
            self.caption.setText("从可信来源选择模型。预测在本机运行，候选框可先在画布上复核。")

    def choose_model(self):
        value, _ = QFileDialog.getOpenFileName(self, "导入本地 YOLO Detection 模型", "", "YOLO 模型 (*.pt *.onnx)")
        if value:
            self.set_model(value)

    def set_model(self, path):
        if self.model_file.text() == str(path):
            self._reset()
        self.model_file.setText(str(path))
        self.model_file.setToolTip(str(path))

    def choose_files(self):
        if self.dataset is None:
            return
        dialog = FileSelectionDialog(self, self.dataset.samples, self.selected_files)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.selected_files = dialog.selected_keys()
            self.scope.setCurrentIndex(self.scope.findData("selected"))
            self._reset()

    def choose_result_files(self):
        if self.result is None:
            return
        candidates = [item.sample for item in self.result.predictions if item.boxes]
        checked = self.result_files if self.result_files is not None else tuple(sample.key for sample in candidates)
        dialog = FileSelectionDialog(self, candidates, checked)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.result_files = set(dialog.selected_keys())
            self.one.setChecked(False)
            self.choose_results.setText(f"写入图片（{len(self.result_files):,}）…")

    def predict(self):
        if self.dataset is None or not self.model_file.text():
            return
        if self.host.busy:
            self.host.notice("另一个任务正在运行。可在任务中心查看进度。")
            return
        path = Path(self.model_file.text())
        options = {"confidence": self.confidence.value(), "iou": self.iou.value(), "image_size": self.image_size.value()}
        samples = self.dataset.samples
        scope = self.scope.currentData()
        if scope == "unlabeled":
            samples = tuple(sample for sample in samples if not sample.boxes and not sample.negative)
        elif scope == "filter":
            keys = self.host.annotation.visible_keys
            samples = tuple(sample for sample in samples if sample.key in keys)
        elif scope == "selected":
            selected = set(self.selected_files)
            samples = tuple(sample for sample in samples if sample.key in selected)
        if not samples:
            self.host.notice("当前范围没有可预测的图片。")
            return
        if path.suffix.casefold() == ".pt" and not self.host.confirm_checkpoint(path):
            return
        generation = self._generation

        def work(progress, cancelled):
            return predict_dataset(path, samples, **options, progress=progress, cancelled=cancelled)

        def done(result):
            if generation == self._generation:
                self._show_results(result)

        self.host.start_job("运行本地模型", work, done, notify=True)

    def _show_results(self, result):
        self.result = result
        self.result_files = None
        self.current_item = None
        self.choose_results.setText("选择写入图片…")
        self.rejected.clear()
        self.mapping = propose_mapping(result.model_classes, self.dataset.classes)
        with QSignalBlocker(self.search):
            self.search.clear()
        with QSignalBlocker(self.result_state):
            self.result_state.setCurrentIndex(0)
        self.search.setEnabled(bool(result.predictions))
        self.result_state.setEnabled(bool(result.predictions))
        self._filter_results()
        self.skipped_model.set_rows(result.skipped)
        self.skipped_button.setEnabled(bool(result.skipped))
        self.skipped_button.setChecked(False)
        self.show_skipped(False)
        self.mapping_button.setEnabled(bool(result.model_classes))
        self.preview_button.setEnabled(any(item.boxes for item in result.predictions))
        self.choose_results.setEnabled(self.preview_button.isEnabled())
        self._caption()

    def _caption(self):
        result = self.result
        count = sum(len(item.boxes) for item in result.predictions)
        skipped = f" · 跳过 {len(result.skipped):,} 张" if result.skipped else ""
        self.caption.setText(f"{len(result.predictions):,} 张 · {count:,} 个候选框 · 已映射 {len(self.mapping)}/{len(result.model_classes)} 类{skipped}")
        self.caption.setToolTip(self.caption.text())

    def _filter_results(self):
        if self.result is None:
            return
        query = self.search.text().strip().casefold()
        state = self.result_state.currentData()
        items = tuple(item for item in self.result.predictions if query in item.sample.key.casefold() and
                      (state is None or bool(item.boxes) == (state == "found")))
        self.result_count.setText(f"{len(items):,} / {len(self.result.predictions):,} 张")
        self.clear_filters.setVisible(bool(query or state))
        key = self.current_item.sample.key if self.current_item else None
        current = next((index for index, item in enumerate(items) if item.sample.key == key), 0)
        self.visible_predictions = items
        with QSignalBlocker(self.samples.selectionModel()):
            self.sample_model.set_rows((item.sample.key, len(item.boxes)) for item in items)
            if items:
                self.samples.setCurrentIndex(self.sample_model.index(current, 0))
        if items:
            self._sample_selected()
        else:
            self._display_item(None, "当前筛选没有匹配的预测图片。" if query or state else "模型没有返回可查看的图片。")

    def _clear_filters(self):
        with QSignalBlocker(self.search):
            self.search.clear()
        with QSignalBlocker(self.result_state):
            self.result_state.setCurrentIndex(0)
        self._filter_results()

    def _sample_selected(self, *_):
        index = self.samples.currentIndex()
        if self.result is not None and index.isValid():
            self._display_item(self.visible_predictions[index.row()])

    def _display_item(self, item, message=""):
        if item is not None and item is self.current_item:
            return
        self.current_item = item
        self.canvas.set_image(item.sample.image_path if item else None, self.dataset.classes if self.dataset else ())
        if not self.canvas.has_image:
            self.canvas.set_empty_message("无法读取此图片。" if item else message)
        self._draw_existing()
        ignored = self.rejected.get(item.sample.key, set()) if item else ()
        boxes = item.boxes if item else ()
        with QSignalBlocker(self.candidate_table):
            self.candidate_table.setRowCount(len(boxes))
            for row_index, box in enumerate(boxes):
                classes = self.result.model_classes
                name = classes[box.class_id] if 0 <= box.class_id < len(classes) else str(box.class_id)
                choice = QTableWidgetItem(name)
                choice.setToolTip(name)
                choice.setFlags(choice.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                choice.setCheckState(Qt.CheckState.Unchecked if row_index in ignored else Qt.CheckState.Checked)
                self.candidate_table.setItem(row_index, 0, choice)
                self.candidate_table.setItem(row_index, 1, QTableWidgetItem(f"{box.score:.1%}"))
        if item is not None:
            self._draw_candidates(item)
        else:
            self.accepted_candidates.clear()
            self.restore_candidates.hide()

    def _draw_existing(self):
        self.canvas.set_boxes(self.current_item.sample.boxes if self.current_item and self.show_manual.isChecked() else ())

    def _draw_candidates(self, item):
        ignored = self.rejected.get(item.sample.key, set())
        self.canvas.set_candidates((box for index, box in enumerate(item.boxes) if index not in ignored),
                                   self.result.model_classes)
        self.accepted_candidates.setText(f"采用 {len(item.boxes) - len(ignored):,} / {len(item.boxes):,}")
        self.restore_candidates.setVisible(bool(ignored))

    def _restore_candidates(self):
        if self.current_item is None:
            return
        self.rejected.pop(self.current_item.sample.key, None)
        item = self.current_item
        self.current_item = None
        self._display_item(item)

    def _choose_candidate(self, choice):
        item = self.current_item
        if item is None or choice.column() != 0:
            return
        ignored = self.rejected.setdefault(item.sample.key, set())
        if choice.checkState() == Qt.CheckState.Checked:
            ignored.discard(choice.row())
        else:
            ignored.add(choice.row())
        self._draw_candidates(item)

    def show_skipped(self, shown=True):
        self.review_stack.setCurrentWidget(self.skipped_view if shown and self.result and self.result.skipped
                                           else self.workspace)

    def edit_mapping(self):
        if self.result is None or not self.result.model_classes:
            return
        dialog = MappingDialog(self, self.result.model_classes, self.dataset.classes, self.mapping)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.mapping = dialog.mapping()
            self._caption()

    def prepare(self):
        if self.result is None:
            return
        result = self.result
        if self.one.isChecked():
            if self.current_item is None:
                self.host.notice("先选择要应用候选框的图片。")
                return
            result = replace(result, predictions=(self.current_item,))
        elif self.result_files is not None:
            result = replace(result, predictions=tuple(
                item for item in result.predictions if item.sample.key in self.result_files
            ))
            if not result.predictions:
                self.host.notice("请先勾选要写入的图片。")
                return
        candidates = []
        for item in result.predictions:
            ignored = self.rejected.get(item.sample.key, set())
            if ignored:
                item = replace(item, boxes=tuple(box for index, box in enumerate(item.boxes) if index not in ignored))
            candidates.append(item)
        result = replace(result, predictions=tuple(candidates))
        append, mapping, dataset = self.append.isChecked(), dict(self.mapping), self.dataset

        def run(progress, cancelled):
            updates = map_predictions(result, mapping, class_count=len(dataset.classes), append=append)
            return plan_predictions(dataset, updates, progress=progress, cancelled=cancelled)

        self.host.start_job("生成 AI 标签预览", run, self.host.show_ai_preview)
