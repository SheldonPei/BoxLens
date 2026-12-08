"""Local model selection, candidate inspection, and explicit AI label plans."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog, QFormLayout,
    QHeaderView, QLineEdit, QScrollArea, QSpinBox, QSplitter, QTableWidget, QTableWidgetItem, QWidget,
)

from ..inference import map_predictions, predict_dataset, propose_mapping
from ..operations import plan_predictions
from .canvas import Canvas
from .common import Page, button, card, checkbox, column, row, table, text_label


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
        self.predict_button = button("运行预测", self.predict, "primary")
        self.header.addWidget(self.predict_button)
        self.model_file = QLineEdit()
        self.model_file.setReadOnly(True)
        self.model_file.setPlaceholderText("选择本地 YOLO Detection 模型（.pt 或 .onnx）")
        self.model_file.setAccessibleName("本地模型路径")
        self.model_file.textChanged.connect(self._reset)
        controls = card()
        config = column(controls, margins=(14, 10, 14, 10))
        model_line = row()
        model_line.addWidget(self.model_file, 1)
        model_line.addWidget(button("导入模型…", self.choose_model))
        config.addLayout(model_line)
        options = row()
        self.confidence = self._score("最低置信度", .25)
        self.iou = self._score("NMS IoU", .70)
        self.image_size = QSpinBox()
        self.image_size.setRange(32, 2048)
        self.image_size.setSingleStep(32)
        self.image_size.setValue(640)
        self.image_size.setAccessibleName("推理尺寸")
        self.image_size.valueChanged.connect(self._reset)
        self.scope = QComboBox()
        self.scope.setAccessibleName("预测数据范围")
        self.scope.addItem("待标注图片", "unlabeled")
        self.scope.addItem("标注页当前筛选", "filter")
        self.scope.addItem("整个数据集", "all")
        self.scope.currentIndexChanged.connect(self._reset)
        for name, control in (("范围", self.scope), ("置信度", self.confidence),
                              ("IoU", self.iou), ("推理尺寸", self.image_size)):
            options.addWidget(text_label(name))
            options.addWidget(control)
        options.addStretch()
        config.addLayout(options)
        self.body.addWidget(controls)

        review = row()
        self.caption = text_label("", "muted", wrap=True)
        review.addWidget(self.caption, 1)
        self.mapping_button = button("类别映射…", self.edit_mapping)
        self.preview_button = button("预览写入…", self.prepare, "primary")
        review.addWidget(self.mapping_button)
        review.addWidget(self.preview_button)
        self.body.addLayout(review)

        display = QSplitter(Qt.Orientation.Horizontal)
        display.setChildrenCollapsible(False)
        self.samples, self.sample_model = table(("预测图片", "候选框"))
        self.samples.setColumnWidth(1, 68)
        self.samples.selectionModel().currentChanged.connect(self._sample_selected)
        display.addWidget(self.samples)
        self.canvas = Canvas(read_only=True)
        display.addWidget(self.canvas)
        candidates = card()
        candidates.setMinimumWidth(166)
        candidate_layout = column(candidates, margins=(8, 8, 8, 8), spacing=6)
        candidate_layout.addWidget(text_label("候选框", "section"))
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
        display.addWidget(candidates)
        display.setStretchFactor(0, 0)
        display.setStretchFactor(1, 1)
        display.setStretchFactor(2, 0)
        display.setSizes([222, 560, 214])
        self.body.addWidget(display, 1)
        apply_options = row()
        self.append = checkbox("为已有标签追加候选框")
        self.append.setToolTip("保留人工框，按同类别重叠阈值过滤重复候选。")
        self.one = checkbox("仅预览当前图片")
        self.show_manual = checkbox("显示现有标注", True)
        self.show_manual.toggled.connect(self._sample_selected)
        apply_options.addWidget(self.append)
        apply_options.addWidget(self.one)
        apply_options.addStretch()
        apply_options.addWidget(self.show_manual)
        apply_options.addWidget(button("适应窗口", self.canvas.fit))
        self.body.addLayout(apply_options)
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
        self.dataset = dataset
        self._reset()

    def _reset(self, *_):
        self.result = None
        self.mapping = {}
        self.rejected = {}
        self.sample_model.set_rows([])
        self.candidate_table.setRowCount(0)
        self.canvas.set_image(None)
        self.mapping_button.setEnabled(False)
        self.preview_button.setEnabled(False)
        self.predict_button.setEnabled(self.dataset is not None and bool(self.model_file.text()))
        if not self.dataset:
            self.caption.setText("打开数据集后可运行本地模型。")
        else:
            self.caption.setText("从可信来源选择模型。预测在本机运行，候选框可先在画布上复核。")

    def choose_model(self):
        value, _ = QFileDialog.getOpenFileName(self, "导入本地 YOLO Detection 模型", "", "YOLO 模型 (*.pt *.onnx)")
        if value:
            self.model_file.setText(value)
            self.model_file.setToolTip(value)

    def predict(self):
        path = Path(self.model_file.text())
        if path.suffix.casefold() == ".pt" and not self.host.confirm_checkpoint(path):
            return
        options = {"confidence": self.confidence.value(), "iou": self.iou.value(), "image_size": self.image_size.value()}
        samples = self.dataset.samples
        scope = self.scope.currentData()
        if scope == "unlabeled":
            samples = tuple(sample for sample in samples if not sample.boxes and not sample.negative)
        elif scope == "filter":
            keys = self.host.annotation.visible_keys
            samples = tuple(sample for sample in samples if sample.key in keys)
        if not samples:
            self.host.notice("当前范围没有可预测的图片。")
            return
        self.host.start_job("运行本地模型", lambda progress, cancelled:
                            predict_dataset(path, samples, **options, progress=progress, cancelled=cancelled), self._show_results)

    def _show_results(self, result):
        self.result = result
        self.rejected.clear()
        self.mapping = propose_mapping(result.model_classes, self.dataset.classes)
        self.sample_model.set_rows((item.sample.key, len(item.boxes)) for item in result.predictions)
        self.mapping_button.setEnabled(bool(result.model_classes))
        self.preview_button.setEnabled(any(item.boxes for item in result.predictions))
        if result.predictions:
            self.samples.setCurrentIndex(self.sample_model.index(0, 0))
        self._caption()

    def _caption(self):
        result = self.result
        count = sum(len(item.boxes) for item in result.predictions)
        skipped = f" · 跳过 {len(result.skipped):,} 张" if result.skipped else ""
        self.caption.setText(f"{len(result.predictions):,} 张 · {count:,} 个候选框 · 已映射 {len(self.mapping)}/{len(result.model_classes)} 类{skipped}")
        self.caption.setToolTip("\n".join(f"{key}：{reason}" for key, reason in result.skipped[:30]))

    def _sample_selected(self, *_):
        index = self.samples.currentIndex()
        if self.result is None or not index.isValid():
            return
        item = self.result.predictions[index.row()]
        self.canvas.set_image(item.sample.image_path, self.dataset.classes)
        if self.show_manual.isChecked():
            self.canvas.set_boxes(item.sample.boxes)
        ignored = self.rejected.get(item.sample.key, set())
        with QSignalBlocker(self.candidate_table):
            self.candidate_table.setRowCount(len(item.boxes))
            for row_index, box in enumerate(item.boxes):
                name = self.result.model_classes[box.class_id]
                choice = QTableWidgetItem(name)
                choice.setToolTip(name)
                choice.setFlags(choice.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                choice.setCheckState(Qt.CheckState.Unchecked if row_index in ignored else Qt.CheckState.Checked)
                self.candidate_table.setItem(row_index, 0, choice)
                self.candidate_table.setItem(row_index, 1, QTableWidgetItem(f"{box.score:.1%}"))
        self._draw_candidates(item)

    def _draw_candidates(self, item):
        ignored = self.rejected.get(item.sample.key, set())
        self.canvas.set_candidates((box for index, box in enumerate(item.boxes) if index not in ignored),
                                   self.result.model_classes)

    def _choose_candidate(self, choice):
        index = self.samples.currentIndex()
        if self.result is None or not index.isValid() or choice.column() != 0:
            return
        item = self.result.predictions[index.row()]
        ignored = self.rejected.setdefault(item.sample.key, set())
        if choice.checkState() == Qt.CheckState.Checked:
            ignored.discard(choice.row())
        else:
            ignored.add(choice.row())
        self._draw_candidates(item)

    def edit_mapping(self):
        dialog = MappingDialog(self, self.result.model_classes, self.dataset.classes, self.mapping)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.mapping = dialog.mapping()
            self._caption()

    def prepare(self):
        if self.result is None:
            return
        result = self.result
        if self.one.isChecked():
            index = self.samples.currentIndex()
            if not index.isValid():
                self.host.notice("先选择要应用候选框的图片。")
                return
            result = replace(result, predictions=(result.predictions[index.row()],))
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

        self.host.start_job("生成 AI 标签预览", run, self.host.show_prediction_preview)
