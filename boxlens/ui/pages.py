"""Overview, quality, batch editing, and split/export pages."""

from __future__ import annotations

import csv
from collections import Counter
from pathlib import Path

from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QComboBox, QDialog, QFileDialog, QGridLayout, QLineEdit, QSpinBox, QWidget

from ..operations import plan_batch
from ..split import SPLITS, load_groups, plan_split
from .annotation import DockWorkspace
from .common import ISSUE_NAMES, SPLIT_NAMES, Page, button, card, checkbox, column, row, table, text_label
from .selection import FileSelectionDialog


class OverviewPage(Page):
    def __init__(self, host):
        super().__init__("概览")
        self.header.addWidget(button("重新扫描", host.rescan))
        self.header.itemAt(self.header.count() - 1).widget().setEnabled(False)
        self.refresh = self.header.itemAt(self.header.count() - 1).widget()
        self.empty = card()
        empty_content = column(self.empty, margins=(24, 24, 24, 24), spacing=12)
        empty_content.addWidget(text_label("打开 YOLO 数据集", "section"))
        empty_content.addWidget(text_label(
            "选择 data.yaml，或打开含 images 和 classes.txt 的文件夹。", "muted", wrap=True
        ))
        choose = row()
        choose.addWidget(button("选择文件夹", host.choose_folder, "primary"))
        choose.addWidget(button("选择 data.yaml", host.choose_yaml))
        choose.addStretch()
        empty_content.addLayout(choose)
        self.body.addWidget(self.empty)

        self.results = QWidget()
        content = column(self.results, spacing=16)
        self.summary = text_label("", "muted", wrap=True)
        content.addWidget(self.summary)
        stats = QGridLayout()
        stats.setHorizontalSpacing(10)
        stats.setVerticalSpacing(10)
        self.values = []
        for index, title in enumerate(("图片总数", "标注框", "待复核无框", "质检问题")):
            panel = card()
            layout = column(panel, margins=(14, 9, 14, 11), spacing=2)
            layout.addWidget(text_label(title, "muted"))
            value = text_label("—", "stat")
            layout.addWidget(value)
            self.values.append(value)
            stats.addWidget(panel, 0, index)
            stats.setColumnStretch(index, 1)
        content.addLayout(stats)
        stats_header = row()
        stats_header.addWidget(text_label("类别分布", "section"))
        stats_header.addStretch()
        stats_header.addWidget(button("查看标注", lambda: host.show_page("annotation")))
        stats_header.addWidget(button("查看质检", lambda: host.show_page("quality")))
        stats_header.addWidget(button("训练模型", lambda: host.show_page("training")))
        content.addLayout(stats_header)
        self.class_view, self.classes = table(("类别", "图片数", "框数"))
        content.addWidget(self.class_view, 1)
        self.body.addWidget(self.results, 1)
        self.spacer = QWidget()
        self.body.addWidget(self.spacer, 1)
        self.results.hide()

    def set_dataset(self, dataset):
        self.empty.hide()
        self.spacer.hide()
        self.results.show()
        self.refresh.setEnabled(True)
        annotated = sum(bool(sample.boxes) for sample in dataset.samples)
        negatives = sum(sample.negative for sample in dataset.samples)
        self.summary.setText(
            f"{len(dataset.classes):,} 个类别  ·  {annotated:,} 张有框图片  ·  {negatives:,} 张已确认负样本"
        )
        box_counts = Counter()
        image_counts = Counter()
        for sample in dataset.samples:
            box_counts.update(box.class_id for box in sample.boxes)
            image_counts.update({box.class_id for box in sample.boxes})
        unreviewed = sum(not sample.boxes and not sample.negative and sample.label_state != "invalid" and
                         sample.image_size is not None for sample in dataset.samples)
        for label, value in zip(self.values, (len(dataset.samples), sum(box_counts.values()), unreviewed, len(dataset.issues))):
            label.setText(f"{value:,}")
        self.classes.set_rows((f"{index} · {name}", image_counts[index], box_counts[index])
                              for index, name in enumerate(dataset.classes))


class QualityPage(Page):
    def __init__(self, host):
        super().__init__("数据质检")
        self.host = host
        self.dataset = None
        self.visible_issues = []
        self.scan_button = button("重新扫描", self.scan, "primary")
        self.export_button = button("导出 CSV", self.export)
        panels = button("面板")
        self.header.addWidget(panels)
        for control in (self.scan_button, self.export_button):
            control.setEnabled(False)
            self.header.addWidget(control)
        tools = row()
        self.filter = QComboBox()
        self.filter.setAccessibleName("问题类型")
        self.filter.addItem("所有问题", None)
        self.filter.currentIndexChanged.connect(self._show_issues)
        self.duplicates = checkbox("检查内容完全相同的图片")
        self.duplicates.setToolTip("按文件内容查找重复图片，扫描时间会变长。")
        tools.addWidget(self.filter)
        tools.addWidget(self.duplicates)
        tools.addStretch()
        self.open_issue = button("定位到标注", self._jump)
        self.open_issue.setEnabled(False)
        tools.addWidget(self.open_issue)
        self.body.addLayout(tools)
        self.view, self.model = table(("路径", "问题", "行", "说明"))
        self.view.setColumnWidth(1, 152)
        self.view.setColumnWidth(2, 46)
        self.view.setColumnWidth(3, 245)
        self.view.doubleClicked.connect(lambda: self._jump())
        self.view.selectionModel().currentChanged.connect(self._set_open)
        self.issue_details = text_label("在列表中选中一条问题以查看详情。", "muted", wrap=True)
        details = card()
        detail_layout = column(details, margins=(12, 10, 12, 10))
        detail_layout.addWidget(self.issue_details)
        detail_layout.addStretch()
        docking = DockWorkspace(host.settings, "quality/workspace")
        docking.setCentralWidget(self.view)
        docking.add_panel("issueDetails", "问题详情", details, Qt.DockWidgetArea.RightDockWidgetArea, 230)
        panels.setMenu(docking.panel_menu(panels))
        self.body.addWidget(docking, 1)
        self.count = text_label("打开数据集后可查看质检结果。", "caption")
        self.body.addWidget(self.count)

    def set_dataset(self, dataset):
        previous = self.filter.currentData()
        self.dataset = dataset
        self.scan_button.setEnabled(True)
        self.filter.blockSignals(True)
        self.filter.clear()
        self.filter.addItem("所有问题", None)
        for code, count in sorted(Counter(issue.code for issue in dataset.issues).items()):
            self.filter.addItem(f"{ISSUE_NAMES.get(code, code)}（{count:,}）", code)
        self.filter.setCurrentIndex(max(0, self.filter.findData(previous)))
        self.filter.blockSignals(False)
        self._show_issues()

    def _show_issues(self, *_):
        code = self.filter.currentData()
        self.visible_issues = [issue for issue in self.dataset.issues if code is None or issue.code == code] if self.dataset else []
        self.model.set_rows((issue.path, ISSUE_NAMES.get(issue.code, issue.code), issue.line, issue.message)
                            for issue in self.visible_issues)
        self.count.setText(f"{len(self.visible_issues):,} 条问题")
        self.export_button.setEnabled(bool(self.visible_issues))
        self._set_open()

    def _set_open(self, *_):
        index = self.view.currentIndex()
        issue = self.visible_issues[index.row()] if index.isValid() else None
        self.open_issue.setEnabled(issue is not None and bool(issue.sample_key))
        self.issue_details.setText(
            f"{ISSUE_NAMES.get(issue.code, issue.code)}\n\n{issue.message}" if issue else
            "在列表中选中一条问题以查看详情。"
        )
        self.issue_details.setToolTip(issue.path if issue else "")

    def _jump(self):
        index = self.view.currentIndex()
        if index.isValid():
            self.host.show_issue(self.visible_issues[index.row()])

    def scan(self):
        self.host.rescan(duplicates=self.duplicates.isChecked())

    def export(self):
        path, _ = QFileDialog.getSaveFileName(self, "导出质检报告", "quality_report.csv", "CSV (*.csv)")
        if not path:
            return
        issues = tuple(self.visible_issues)

        def run(progress, cancelled):
            with Path(path).open("w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.writer(handle)
                writer.writerow(("路径", "问题", "行", "说明"))
                writer.writerows((issue.path, ISSUE_NAMES.get(issue.code, issue.code), issue.line, issue.message) for issue in issues)
            return Path(path)

        self.host.start_job("导出质检报告", run, lambda value: self.host.notice(f"已保存报告到 {value}"))


ACTIONS = (
    ("drop_class", "删除指定类别的框"), ("reclassify", "批量更改框类别"),
    ("clear", "清空标签文件"), ("delete_file", "删除整个标签文件"),
    ("rename_class", "更改类别名称"), ("merge_classes", "合并类别"), ("reorder_classes", "重排类别编号"),
)
GLOBAL_ACTIONS = {"rename_class", "merge_classes", "reorder_classes"}


def preview_rows(plan):
    for change in plan.changes:
        action = "删除文件" if change.after is None else "更新"
        if any(issue.code == "read_only_label" for issue in change.sample.issues):
            action += " · 仅可导出副本"
        yield change.sample.key, change.before_count, change.after_count, action
    yield from ((key, "", "", reason) for key, reason in plan.skipped)


def plan_caption(plan):
    before = sum(change.before_count for change in plan.changes)
    after = sum(change.after_count for change in plan.changes)
    empty = sum(change.before_count > 0 and change.after_count == 0 for change in plan.changes)
    return f"{len(plan.changes):,} 张图片 · {before:,} → {after:,} 个框 · {empty:,} 张变为无框 · 跳过 {len(plan.skipped):,} 项"


class BatchPage(Page):
    def __init__(self, host):
        super().__init__("批量操作")
        self.host = host
        self.dataset = None
        self.selected_files = ()
        self.plan = None
        panels = button("面板")
        self.header.addWidget(panels)
        self.header.addWidget(button("操作历史", host.show_history))
        parameters = card()
        fields = QGridLayout(parameters)
        fields.setContentsMargins(16, 12, 16, 12)
        fields.setHorizontalSpacing(10)
        fields.setVerticalSpacing(8)
        self.action = QComboBox()
        for key, name in ACTIONS:
            self.action.addItem(name, key)
        self.scope = QComboBox()
        self.scope.addItem("整个数据集", "all")
        self.scope.addItem("标注页当前筛选", "filtered")
        self.scope.addItem("自选文件", "selected")
        self.source_class, self.target_class = QComboBox(), QComboBox()
        self.new_name, self.order = QLineEdit(), QLineEdit()
        self.order.setPlaceholderText("例如 2, 0, 1")
        self.fields = {}
        controls = (("操作", self.action), ("范围", self.scope), ("原类别", self.source_class),
                    ("目标类别", self.target_class), ("新名称", self.new_name), ("原编号的新顺序", self.order))
        for index, (name, control) in enumerate(controls):
            line, side = divmod(index, 2)
            col = side * 2
            label = text_label(name)
            label.setBuddy(control)
            fields.addWidget(label, line, col)
            fields.addWidget(control, line, col + 1)
            self.fields[control] = label
            signal = control.currentIndexChanged if isinstance(control, QComboBox) else control.textChanged
            signal.connect(self._changed)
        fields.setColumnStretch(1, 1)
        fields.setColumnStretch(3, 1)
        self.file_picker = button("选择多个文件…", self.choose_files)
        fields.addWidget(self.file_picker, 3, 0, 1, 2)
        self.selection_count = text_label("", "muted")
        fields.addWidget(self.selection_count, 3, 2, 1, 2)
        self.info = text_label("", "muted", wrap=True)
        actions = row()
        self.preview_button = button("生成预览", self.preview, "primary")
        self.write_button = button("就地应用…", lambda: self._apply(True), "danger")
        self.copy_button = button("导出修改后的副本…", lambda: self._apply(False))
        actions.addWidget(self.preview_button)
        actions.addStretch()
        actions.addWidget(self.write_button)
        actions.addWidget(self.copy_button)
        self.preview_view, self.preview_model = table(("图片", "原框数", "新框数", "计划变更"))
        self.preview_view.setColumnWidth(1, 72)
        self.preview_view.setColumnWidth(2, 72)
        self.preview_view.setColumnWidth(3, 225)
        docking = DockWorkspace(getattr(host, "settings", QSettings("BoxLens", "BoxLens")), "batch/workspace")
        preview_panel = QWidget()
        preview = column(preview_panel)
        preview.addWidget(self.info)
        preview.addLayout(actions)
        preview.addWidget(self.preview_view, 1)
        docking.setCentralWidget(preview_panel)
        docking.add_panel("batchOptions", "操作范围与参数", parameters, Qt.DockWidgetArea.TopDockWidgetArea, 300)
        panels.setMenu(docking.panel_menu(panels))
        self.body.addWidget(docking, 1)
        self._changed()

    def set_dataset(self, dataset):
        if self.dataset is None or self.dataset.source != dataset.source:
            self.selected_files = ()
        else:
            checked = set(self.selected_files)
            self.selected_files = tuple(sample.key for sample in dataset.samples if sample.key in checked)
        self.dataset = dataset
        for combo in (self.source_class, self.target_class):
            combo.blockSignals(True)
            combo.clear()
            for index, name in enumerate(dataset.classes):
                combo.addItem(f"{index} · {name}", index)
            combo.blockSignals(False)
        if self.target_class.count() > 1:
            self.target_class.setCurrentIndex(1)
        self._changed()

    def choose_files(self):
        dialog = FileSelectionDialog(self, self.dataset.samples, self.selected_files)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.set_selected_files(dialog.selected_keys())

    def set_selected_files(self, keys):
        if self.dataset is None or self.action.currentData() in GLOBAL_ACTIONS:
            return
        checked = set(keys)
        self.selected_files = tuple(sample.key for sample in self.dataset.samples if sample.key in checked)
        self.scope.setCurrentIndex(self.scope.findData("selected"))
        self._changed()

    def _changed(self, *_):
        action = self.action.currentData()
        global_action = action in GLOBAL_ACTIONS
        field_states = {
            self.source_class: action in ("drop_class", "reclassify", "rename_class", "merge_classes"),
            self.target_class: action in ("reclassify", "merge_classes"),
            self.new_name: action == "rename_class", self.order: action == "reorder_classes",
        }
        for field, visible in field_states.items():
            field.setVisible(visible)
            self.fields[field].setVisible(visible)
        self.scope.setEnabled(not global_action)
        if global_action:
            self.scope.setCurrentIndex(0)
        self.file_picker.setVisible(not global_action)
        self.file_picker.setEnabled(self.dataset is not None)
        self.selection_count.setVisible(not global_action)
        self.selection_count.setText(f"自选 {len(self.selected_files):,} 张")
        self.plan = None
        self.preview_model.set_rows([])
        self.preview_button.setEnabled(self.dataset is not None and
                                       (self.scope.currentData() != "selected" or bool(self.selected_files)))
        self.copy_button.setEnabled(False)
        self.write_button.setEnabled(False)
        self.info.setText(
            "打开数据集后可以生成批量预览。" if self.dataset is None else
            "类别表变更应用于整个数据集，需导出新副本。" if global_action else
            "生成预览后核对受影响的图片和框。默认使用副本保留源数据。"
        )

    def preview(self):
        action = self.action.currentData()
        dataset = self.dataset
        scopes = {"all": None, "filtered": tuple(self.host.annotation.visible_keys), "selected": self.selected_files}
        scope = scopes[self.scope.currentData()]
        if scope == ():
            self.host.notice("当前操作范围没有已选图片。")
            return
        source, target = self.source_class.currentData(), self.target_class.currentData()
        order, name = None, self.new_name.text().strip()
        if action == "reorder_classes":
            try:
                order = [int(item.strip()) for item in self.order.text().replace("，", ",").split(",")]
            except ValueError:
                self.host.report_error("请用逗号分隔原类别编号，例如 2, 0, 1。")
                return

        def run(progress, cancelled):
            return plan_batch(dataset, action, keys=scope, source=source, target=target, name=name,
                              order=order, progress=progress, cancelled=cancelled)

        self.host.start_job("生成批量预览", run, self._show_plan)

    def _show_plan(self, plan):
        self.plan = plan
        self.preview_model.set_rows(preview_rows(plan))
        mapping = "  ·  " + "，".join(f"{old} → {new}" for old, new in plan.mapping) if plan.mapping else ""
        names = "  ·  新类别表 " + " / ".join(plan.classes) if plan.classes != self.dataset.classes else ""
        self.info.setText(plan_caption(plan) + mapping + names)
        self.copy_button.setEnabled(bool(plan.changes) or plan.classes != self.dataset.classes)
        self.write_button.setEnabled(bool(plan.changes) and plan.action not in GLOBAL_ACTIONS)

    def _apply(self, inplace):
        if self.plan is not None:
            self.host.apply_batch(self.plan, inplace=inplace)


class SplitPage(Page):
    def __init__(self, host):
        super().__init__("数据集划分")
        self.host = host
        self.dataset = None
        self.plan = None
        panels = button("面板")
        self.header.addWidget(panels)
        inputs = card()
        layout = column(inputs, margins=(14, 12, 14, 12), spacing=9)
        values = row()
        self.ratios = []
        for name, default in zip(("训练集", "验证集", "测试集"), (80, 10, 10)):
            field = QSpinBox()
            field.setRange(0, 100)
            field.setSuffix(" %")
            field.setValue(default)
            field.setAccessibleName(name + "比例")
            field.valueChanged.connect(self._invalidate)
            self.ratios.append(field)
            values.addWidget(text_label(name))
            values.addWidget(field)
        self.seed = QSpinBox()
        self.seed.setRange(0, 2_147_483_647)
        self.seed.setValue(42)
        self.seed.setAccessibleName("随机种子")
        self.seed.valueChanged.connect(self._invalidate)
        values.addWidget(text_label("随机种子"))
        values.addWidget(self.seed)
        values.addStretch()
        layout.addLayout(values)
        self.include_unreviewed = checkbox("纳入尚未复核的无框图片", True)
        self.include_unreviewed.toggled.connect(self._invalidate)
        self.group_path = QLineEdit()
        self.group_path.setReadOnly(True)
        self.group_path.setPlaceholderText("分组 CSV（可选，列名为 path 和 group）")
        self.group_path.setAccessibleName("分组 CSV 路径")
        self.group_path.textChanged.connect(self._invalidate)
        group = row()
        group.addWidget(self.group_path, 1)
        group.addWidget(button("选择 CSV", self._choose_groups))
        group.addWidget(button("清除", self.group_path.clear))
        layout.addLayout(group)
        layout.addWidget(self.include_unreviewed)

        actions = row()
        self.preview_button = button("生成划分预览", self.preview, "primary")
        self.preview_button.setEnabled(False)
        self.export_button = button("导出数据集…", self._export)
        actions.addWidget(self.preview_button)
        actions.addStretch()
        actions.addWidget(self.export_button)
        self.caption = text_label("", "muted", wrap=True)
        self.summary_view, self.summary = table(("集合", "图片数", "占比", "框数", "覆盖类别", "已确认负样本"), stretch=4)
        self.summary_view.setMaximumHeight(139)
        self.files_view, self.files = table(("图片", "集合", "组标识 / 排除原因"))
        self.files_view.setColumnWidth(2, 215)
        preview_panel = QWidget()
        previews = column(preview_panel)
        previews.addLayout(actions)
        previews.addWidget(self.caption)
        previews.addWidget(self.summary_view)
        previews.addWidget(self.files_view, 1)
        docking = DockWorkspace(host.settings, "split/workspace")
        docking.setCentralWidget(preview_panel)
        docking.add_panel("splitOptions", "划分参数", inputs, Qt.DockWidgetArea.TopDockWidgetArea, 300)
        panels.setMenu(docking.panel_menu(panels))
        self.body.addWidget(docking, 1)
        self._invalidate()

    def set_dataset(self, dataset):
        if self.dataset is not None and self.dataset.source != dataset.source:
            self.group_path.clear()
        self.dataset = dataset
        self.preview_button.setEnabled(True)
        self._invalidate()

    def _invalidate(self, *_):
        self.plan = None
        self.export_button.setEnabled(False)
        self.summary.set_rows([])
        self.files.set_rows([])
        self.caption.setText("先打开数据集。" if self.dataset is None else "不需要测试集时，可填写 80 / 20 / 0。")

    def _choose_groups(self):
        path, _ = QFileDialog.getOpenFileName(self, "选择分组 CSV", "", "CSV (*.csv)")
        if path:
            self.group_path.setText(path)

    def preview(self):
        ratios = tuple(field.value() for field in self.ratios)
        csv_path = self.group_path.text()
        dataset, seed, include = self.dataset, self.seed.value(), self.include_unreviewed.isChecked()

        def run(progress, cancelled):
            groups = load_groups(Path(csv_path)) if csv_path else None
            return plan_split(dataset, ratios, seed, groups, include)

        self.host.start_job("生成划分预览", run, self._show_preview)

    def _show_preview(self, plan):
        self.plan = plan
        count = len(plan.entries)
        summaries = []
        missing_classes = []
        for key in SPLITS:
            samples = [item.sample for item in plan.entries if item.split == key]
            if not samples:
                continue
            boxes = [box for sample in samples for box in sample.boxes]
            coverage = {box.class_id for box in boxes}
            missing = [name for index, name in enumerate(self.dataset.classes) if index not in coverage]
            if missing:
                missing_classes.append(f"{SPLIT_NAMES[key]}缺少 {'、'.join(missing[:6])}" + (" 等类别" if len(missing) > 6 else ""))
            summaries.append((SPLIT_NAMES[key], len(samples), f"{len(samples) / count:.1%}", len(boxes),
                              f"{len(coverage)} / {len(self.dataset.classes)}", sum(sample.negative for sample in samples)))
        self.summary.set_rows(summaries)
        self.files.set_rows([(item.sample.key, SPLIT_NAMES[item.split], item.group) for item in plan.entries] +
                            [(key, "排除", reason) for key, reason in plan.excluded])
        unreviewed = sum(not item.sample.boxes and not item.sample.negative for item in plan.entries)
        notes = [f"纳入 {count:,} 张（{unreviewed:,} 张待复核无框图），排除 {len(plan.excluded):,} 张"]
        if plan.missing_groups:
            notes.append(f"{plan.missing_groups:,} 张未匹配组标识，按独立样本分配")
        self.caption.setText("。".join(notes + missing_classes) + "。")
        self.export_button.setEnabled(True)

    def _export(self):
        if self.plan is not None:
            self.host.save_split(self.plan)
