"""Overview, quality, batch editing, and split/export pages."""

from __future__ import annotations

import csv
from collections import Counter
from pathlib import Path

from PyQt6.QtCore import QRect, QSize, Qt, QThreadPool, pyqtSignal, pyqtSlot
from PyQt6.QtGui import QPainter, QPalette, QPixmap
from PyQt6.QtWidgets import (
    QApplication, QAbstractItemView, QComboBox, QDialog, QDockWidget, QFileDialog, QGridLayout,
    QLineEdit, QMenu, QSizePolicy, QSlider, QSpinBox, QStyledItemDelegate, QStyle, QStyleOptionProgressBar, QWidget,
)

from ..operations import plan_batch
from ..split import Assignment, SPLITS, SplitPlan, find_similar_images, find_split_duplicates, load_groups, plan_split
from .annotation import DockWorkspace, Thumbnail, ThumbnailSignals
from .common import ISSUE_NAMES, SPLIT_NAMES, Page, button, card, checkbox, column, row, table, text_label
from .environment import EnvironmentPanel
from .media_drop import LocalFileDrop
from .motion import AnimatedStack, SmoothProgress, animation
from .selection import FileSelectionDialog


def _workspace(host, key, content, panel, name, title, control, *, left=False):
    workspace = DockWorkspace(host, key)
    workspace.setCentralWidget(content)
    area = Qt.DockWidgetArea.LeftDockWidgetArea if left else Qt.DockWidgetArea.RightDockWidgetArea
    dock = workspace.add_panel(name, title, panel, area, 258)
    dock.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetClosable)
    control.setMenu(workspace.panel_menu(control))
    return workspace


class SimilarityResults(QWidget):
    def __init__(self, host, headers, back):
        super().__init__()
        self.host = host
        self.pairs = ()
        self.key = lambda sample: sample.key
        layout = column(self)
        actions = row()
        actions.addWidget(button("返回", back))
        self.summary = text_label("", "field", wrap=True)
        actions.addWidget(self.summary, 1)
        self.left = button("查看图片 A", lambda: self.inspect(0))
        self.right = button("查看图片 B", lambda: self.inspect(1))
        actions.addWidget(self.left)
        actions.addWidget(self.right)
        layout.addLayout(actions)
        self.view, self.model = table(headers)
        self.view.selectionModel().selectionChanged.connect(self._selection)
        self.view.doubleClicked.connect(lambda: self.inspect(0))
        layout.addWidget(self.view, 1)
        preview = self.preview_panel = card()
        preview_layout = column(preview, margins=(12, 8, 12, 7), spacing=3)
        self.preview = ComparisonPreview()
        preview_layout.addWidget(self.preview)
        slide = row()
        slide.addWidget(text_label("A", "caption"))
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, 100)
        self.slider.setValue(50)
        self.slider.setAccessibleName("比较图片 A 和 B")
        self.slider.valueChanged.connect(self.preview.set_position)
        self.preview.position_changed.connect(self.slider.setValue)
        slide.addWidget(self.slider, 1)
        slide.addWidget(text_label("B", "caption"))
        preview_layout.addLayout(slide)
        layout.addWidget(preview)
        self._selection()

    def show_pairs(self, result, rows, key, sample=lambda value: value):
        self.pairs, skipped, truncated = result
        self.key = key
        self.sample = sample
        summary = f"发现 {len(self.pairs):,} 对相似图片 · 跳过 {len(skipped):,} 张无法读取的图片"
        if truncated:
            summary += f" · 已达到 {len(self.pairs):,} 对显示上限"
        self.summary.setText(summary)
        self.model.set_rows(rows)
        self._selection()

    def _selection(self, *_):
        indexes = self.view.selectionModel().selectedRows()
        self.left.setEnabled(bool(indexes))
        self.right.setEnabled(bool(indexes))
        self.preview_panel.setVisible(bool(indexes))
        if indexes:
            self.slider.setValue(50)
            self.preview.load(*(self.sample(value).image_path for value in self.pairs[indexes[0].row()][:2]))

    def inspect(self, side):
        indexes = self.view.selectionModel().selectedRows()
        if indexes and self.host.annotation.focus_sample(self.key(self.pairs[indexes[0].row()][side])):
            self.host.show_page("annotation")


class ComparisonPreview(QWidget):
    position_changed = pyqtSignal(int)

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(126)
        self.setAccessibleName("相似图片比较预览")
        self.setCursor(Qt.CursorShape.SplitHCursor)
        self.pictures = [None, None]
        self.pending = 0
        self.generation = 0
        self.position = 50
        self.signals = ThumbnailSignals(self)
        self.signals.loaded.connect(self._loaded)

    def load(self, left, right):
        self.generation += 1
        self.pending = 2
        self.pictures = [None, None]
        for side, path in enumerate((left, right)):
            task = Thumbnail((self.generation, side), path, self.signals, QSize(920, 360))
            QThreadPool.globalInstance().start(task)
        self.update()

    @pyqtSlot(object, object)
    def _loaded(self, key, image):
        generation, side = key
        if generation == self.generation:
            self.pending -= 1
            self.pictures[side] = QPixmap.fromImage(image) if not image.isNull() else None
            self.update()

    def set_position(self, position):
        self.position = position
        self.update()

    def _drag(self, event):
        if self.width():
            self.position_changed.emit(round(100 * event.position().x() / self.width()))

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag(event)

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.MouseButton.LeftButton:
            self._drag(event)

    def paintEvent(self, _event):
        painter = QPainter(self)
        palette = self.palette()
        painter.fillRect(self.rect(), palette.color(QPalette.ColorRole.Base))
        edge = self.width() * self.position // 100
        for side, clip in enumerate((QRect(0, 0, edge, self.height()),
                                     QRect(edge, 0, self.width() - edge, self.height()))):
            picture = self.pictures[side]
            painter.setClipRect(clip)
            if picture is not None:
                size = picture.size().scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio)
                target = QRect((self.width() - size.width()) // 2, (self.height() - size.height()) // 2,
                               size.width(), size.height())
                painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
                painter.drawPixmap(target, picture)
            elif not self.pending:
                painter.setPen(palette.color(QPalette.ColorRole.Text))
                painter.drawText(clip, Qt.AlignmentFlag.AlignCenter, "图片无法预览")
        painter.setClipping(False)
        painter.setPen(palette.color(QPalette.ColorRole.Highlight))
        painter.drawLine(edge, 0, edge, self.height())


class DistributionBars(QStyledItemDelegate):
    def __init__(self, view, maximum, value=int):
        super().__init__(view)
        self.maximum = maximum
        self.value = value

    def paint(self, painter, option, index):
        value = self.value(index.data())
        super().paint(painter, option, index)
        bar = QStyleOptionProgressBar()
        bar.rect = option.rect.adjusted(3, option.rect.height() - 6, -3, -2)
        bar.palette = option.palette
        bar.minimum, bar.maximum = 0, self.maximum()
        bar.progress = value
        bar.textVisible = False
        if bar.maximum:
            QApplication.style().drawControl(QStyle.ControlElement.CE_ProgressBar, bar, painter)


class OverviewPage(Page):
    def __init__(self, host):
        super().__init__("项目概览")
        self.host = host
        self.refresh = button("重新扫描", host.rescan)
        self.refresh.setEnabled(False)
        self.header.addWidget(self.refresh)
        self.empty = LocalFileDrop(self._accept_dataset, lambda paths: host.open_path(paths[0]))
        empty_content = column(self.empty, margins=(24, 24, 24, 24), spacing=12)
        empty_content.addWidget(text_label("打开 YOLO 数据集", "section"))
        empty_content.addWidget(text_label(
            "将 data.yaml 或数据集文件夹拖到此处，也可以用下方按钮打开。", "muted", wrap=True
        ))
        choose = row()
        choose.addWidget(button("选择文件夹", host.choose_folder, "primary"))
        choose.addWidget(button("选择 data.yaml", host.choose_yaml))
        choose.addWidget(button("自定义数据路径", host.choose_paths))
        choose.addStretch()
        empty_content.addLayout(choose)
        shortcuts = row()
        for key, title in (("annotation", "手工标注"), ("quality", "数据质检"), ("training", "模型训练")):
            shortcuts.addWidget(button(title, lambda _checked=False, page=key: host.show_page(page)))
        shortcuts.addStretch()
        empty_content.addLayout(shortcuts)
        self.body.addWidget(self.empty)

        self.results = QWidget()
        content = column(self.results, spacing=16)
        self.dataset_path = text_label("", "caption")
        self.dataset_path.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.dataset_path.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        content.addWidget(self.dataset_path)
        self.summary = text_label("", "muted", wrap=True)
        content.addWidget(self.summary)
        stats = QGridLayout()
        stats.setHorizontalSpacing(10)
        stats.setVerticalSpacing(10)
        self.values = []
        self.metric_numbers = [0] * 4
        self.metric_animation = None
        for index, title in enumerate(("图片总数", "标注框", "已确认负样本", "质检问题")):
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
        self.class_maxima = [0, 0]
        for col in (1, 2):
            self.class_view.setItemDelegateForColumn(
                col, DistributionBars(self.class_view, lambda index=col - 1: self.class_maxima[index]))
        coverage = card()
        counts = column(coverage, margins=(12, 10, 12, 10), spacing=6)
        counts.addWidget(text_label("标注进度", "section"))
        self.coverage = SmoothProgress(motion_enabled=host.motion_enabled)
        self.coverage.setAccessibleName("标注进度")
        counts.addWidget(self.coverage)
        self.coverage_label = text_label("", "caption", wrap=True)
        counts.addWidget(self.coverage_label)
        self.split_counts = text_label("", "caption", wrap=True)
        counts.addWidget(self.split_counts)
        counts.addStretch()
        distribution = row()
        distribution.addWidget(self.class_view, 3)
        distribution.addWidget(coverage, 1)
        content.addLayout(distribution, 1)
        self.body.addWidget(self.results, 1)
        self.environment = EnvironmentPanel(host)
        self.environment_button = self.environment.refresh_button
        self.body.addWidget(self.environment, 1)
        self.results.hide()

    def set_dataset(self, dataset):
        self.empty.hide()
        self.results.show()
        self.refresh.setEnabled(True)
        self.dataset_path.setText(dataset.root.as_posix())
        self.dataset_path.setToolTip(str(dataset.root))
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
        total = len(dataset.samples)
        reviewed = sum(sample.label_state == "valid" or sample.negative for sample in dataset.samples)
        self.coverage.setValue(round(100 * reviewed / total) if total else 0)
        self.coverage_label.setText(f"{reviewed:,} / {total:,} 张有有效标签或已确认负样本")
        splits = Counter(sample.split for sample in dataset.samples)
        self.split_counts.setText("\n".join(f"{name}  {splits[key]:,} 张" for key, name in SPLIT_NAMES.items()))
        self._update_metrics((total, sum(box_counts.values()), negatives, len(dataset.issues)))
        self.class_maxima = [max(counts.values(), default=0) for counts in (image_counts, box_counts)]
        self.classes.set_rows((f"{index} · {name}", image_counts[index], box_counts[index])
                              for index, name in enumerate(dataset.classes))

    def _accept_dataset(self, paths):
        return not self.host.busy and len(paths) == 1 and (
            paths[0].is_dir() or paths[0].suffix.casefold() in {".yaml", ".yml"})

    def _update_metrics(self, target):
        if self.metric_animation is not None:
            self.metric_animation.stop()
            self.metric_animation.deleteLater()
            self.metric_animation = None
        old = tuple(self.metric_numbers)

        def tick(amount):
            for index, (label, start, end) in enumerate(zip(self.values, old, target)):
                number = round(start + (end - start) * amount)
                label.setText(f"{number:,}")
                self.metric_numbers[index] = number

        if self.host.motion_enabled() and self.isVisible() and old != target:
            self.metric_animation = animation(self, tick, 230)
            self.metric_animation.start()
        else:
            tick(1)


class QualityPage(Page):
    def __init__(self, host):
        super().__init__("数据质检")
        self.host = host
        self.dataset = None
        self.visible_issues = []
        self.scan_button = button("完整性扫描", self.scan, "primary")
        self.export_button = button("导出 CSV", self.export)
        self.similarity_button = button("相似度检测", self.open_similarity)
        self.similarity_button.setCheckable(True)
        panels = button("面板")
        self.header.addWidget(panels)
        for control in (self.similarity_button, self.export_button, self.scan_button):
            control.setEnabled(False)
            self.header.addWidget(control)
        default = QWidget()
        content = column(default)
        tools = row()
        self.filter = QComboBox()
        self.filter.setAccessibleName("问题类型")
        self.filter.addItem("所有问题", None)
        self.filter.currentIndexChanged.connect(self._show_issues)
        self.search = QLineEdit()
        self.search.setAccessibleName("筛选问题路径或说明")
        self.search.setPlaceholderText("搜索路径或说明")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._show_issues)
        self.duplicates = checkbox("查重复图")
        self.duplicates.setToolTip("按文件内容查找重复图片，扫描时间会变长。")
        tools.addWidget(self.filter)
        tools.addWidget(self.search, 1)
        tools.addWidget(self.duplicates)
        self.open_issue = button("定位到标注", self._jump)
        self.open_issue.setEnabled(False)
        tools.addWidget(self.open_issue)
        content.addLayout(tools)
        self.view, self.model = table(("路径", "问题", "行", "说明"))
        self.view.setColumnWidth(1, 152)
        self.view.setColumnWidth(2, 46)
        self.view.setColumnWidth(3, 245)
        self.view.doubleClicked.connect(lambda: self._jump())
        self.view.selectionModel().currentChanged.connect(self._set_open)
        self.view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.view.customContextMenuRequested.connect(self._issue_menu)
        self.issue_details = text_label("在列表中选中一条问题以查看详情。", "muted", wrap=True)
        details = card()
        detail_layout = column(details, margins=(12, 10, 12, 10))
        detail_layout.addWidget(self.issue_details)
        detail_layout.addStretch()
        self.workspace = _workspace(host, "quality_layout", self.view, details, "issue", "问题详情", panels)
        content.addWidget(self.workspace, 1)
        counts = row()
        self.count = text_label("打开数据集后可查看质检结果。", "caption")
        counts.addWidget(self.count, 1)
        self.reset_filter = button("清除筛选", self._clear_filters, "flat")
        self.reset_filter.hide()
        counts.addWidget(self.reset_filter)
        content.addLayout(counts)
        self.similarity_options = self._similarity_form()
        content.insertWidget(1, self.similarity_options)
        self.stack = AnimatedStack(motion_enabled=host.motion_enabled)
        self.stack.addWidget(default)
        self.similarities = SimilarityResults(host, ("图片 A", "图片 B", "相似度"), self._back)
        self.stack.addWidget(self.similarities)
        self.body.addWidget(self.stack, 1)

    def reset_layout(self):
        self.workspace.reset_layout()

    def set_dataset(self, dataset):
        previous = self.filter.currentData()
        if self.dataset is not None and self.dataset.source != dataset.source:
            self.search.clear()
        self.dataset = dataset
        self._back()
        self.scan_button.setEnabled(True)
        self.similarity_button.setEnabled(True)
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
        query = self.search.text().casefold().strip()
        issues = self.dataset.issues if self.dataset else ()
        self.visible_issues = [issue for issue in issues
                               if (code is None or issue.code == code) and
                               query in f"{issue.path} {issue.message}".casefold()]
        self.model.set_rows((self._display_path(issue), ISSUE_NAMES.get(issue.code, issue.code), issue.line, issue.message)
                            for issue in self.visible_issues)
        if self.dataset is not None:
            matched = len(self.visible_issues)
            total = len(issues)
            self.count.setText(f"显示 {matched:,} / {total:,} 条问题" if matched else
                               "当前筛选没有匹配的问题。" if total else "未发现质检问题。")
        self.reset_filter.setVisible(bool(query or code is not None))
        self.export_button.setEnabled(bool(self.visible_issues))
        self._set_open()

    def _clear_filters(self):
        self.search.clear()
        self.filter.setCurrentIndex(0)

    def _issue_menu(self, point):
        index = self.view.indexAt(point)
        if not index.isValid():
            return
        self.view.setCurrentIndex(index)
        issue = self.visible_issues[index.row()]
        menu = QMenu(self.view)
        menu.addAction("定位到标注", self._jump).setEnabled(bool(issue.sample_key))
        menu.addAction("复制问题路径", lambda: QApplication.clipboard().setText(str(issue.path)))
        menu.exec(self.view.viewport().mapToGlobal(point))

    def _set_open(self, *_):
        index = self.view.currentIndex()
        issue = self.visible_issues[index.row()] if index.isValid() else None
        self.open_issue.setEnabled(issue is not None and bool(issue.sample_key))
        self.issue_details.setText(
            f"{ISSUE_NAMES.get(issue.code, issue.code)}\n\n{self._display_path(issue)}\n\n{issue.message}" if issue else
            "在列表中选中一条问题以查看详情。"
        )
        self.issue_details.setToolTip(issue.path if issue else "")

    def _jump(self):
        index = self.view.currentIndex()
        if index.isValid() and self.visible_issues[index.row()].sample_key:
            self.host.show_issue(self.visible_issues[index.row()])

    def scan(self):
        self.host.rescan(duplicates=self.duplicates.isChecked(), verify_images=True)

    def _display_path(self, issue):
        try:
            return Path(issue.path).relative_to(self.dataset.root).as_posix()
        except ValueError:
            return issue.path

    def _back(self):
        self.stack.setCurrentIndex(0)

    def _similarity_form(self):
        methods = (
            ("感知哈希（pHash）", "phash", "6", "范围 0–64，数值越小越相似。"),
            ("精确重复（SHA-256）", "exact", "100", "检测文件内容完全相同的图片。"),
            ("结构相似度（SSIM）", "ssim", "85", "范围 0–100，比较整体结构。"),
            ("颜色直方图", "histogram", "90", "范围 0–100，比较色彩分布。"),
        )
        panel = card()
        layout = column(panel, margins=(12, 8, 12, 8), spacing=5)
        controls = row()
        self.algorithm, self.threshold = QComboBox(), QLineEdit()
        self.algorithm.setAccessibleName("相似度算法")
        self.threshold.setAccessibleName("相似度阈值")
        self.threshold.setMaximumWidth(76)
        for name, algorithm, default, help_text in methods:
            self.algorithm.addItem(name, (algorithm, default, help_text))
        controls.addWidget(self.algorithm)
        controls.addWidget(text_label("阈值"))
        controls.addWidget(self.threshold)
        controls.addStretch()
        self.detect_similarity = button("开始检测", self._start_similarity, "primary")
        controls.addWidget(self.detect_similarity)
        layout.addLayout(controls)
        self.similarity_hint = text_label("", "caption", wrap=True)
        layout.addWidget(self.similarity_hint)
        self.algorithm.currentIndexChanged.connect(self._change_algorithm)
        self.threshold.textChanged.connect(self._similarity_threshold)
        self._change_algorithm()
        panel.hide()
        return panel

    def open_similarity(self):
        if self.dataset is None or self.host.busy:
            return
        self._back()
        self.similarity_options.setVisible(self.similarity_button.isChecked())
        if self.similarity_options.isVisible():
            self.algorithm.setFocus()

    def _change_algorithm(self, *_):
        algorithm, default, _ = self.algorithm.currentData()
        self.threshold.setEnabled(algorithm != "exact")
        self.threshold.setText(default)
        self._similarity_threshold()

    def _similarity_threshold(self, *_):
        algorithm, _, help_text = self.algorithm.currentData()
        try:
            value = int(self.threshold.text()) if algorithm == "phash" else float(self.threshold.text())
            find_similar_images((), method=algorithm, threshold=value)
        except ValueError:
            self.similarity_hint.setText(f"阈值无效。{help_text}")
            self.detect_similarity.setEnabled(False)
            return None
        self.similarity_hint.setText(help_text)
        self.detect_similarity.setEnabled(True)
        return value

    def _start_similarity(self):
        if self.dataset is None or self.host.busy:
            return
        value = self._similarity_threshold()
        if value is None:
            self.threshold.setFocus()
            return
        samples = self.dataset.samples
        algorithm = self.algorithm.currentData()[0]

        def work(progress, cancelled):
            return find_similar_images(samples, method=algorithm, threshold=value, progress=progress, cancelled=cancelled)

        self.host.start_job("相似度检测", work, lambda result: self._show_similarity(algorithm, result))

    def _show_similarity(self, algorithm, result):
        pairs, _, _ = result
        metric = "哈希距离" if algorithm == "phash" else "相似度（%）"
        self.similarities.model.headers = ("图片 A", "图片 B", metric)
        rows = ((left.key, right.key, int(score) if algorithm == "phash" else f"{score:.2f}")
                for left, right, score in pairs)
        self.similarities.show_pairs(result, rows, lambda sample: sample.key)
        self.stack.setCurrentWidget(self.similarities)

    def export(self):
        if not self.visible_issues:
            return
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


def operation_name(value):
    return dict(ACTIONS).get(value, {"edit": "手工标注", "ai": "AI 标注"}.get(value, value))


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
            label = text_label(name)
            label.setBuddy(control)
            fields.addWidget(label, 2 * index, 0)
            fields.addWidget(control, 2 * index + 1, 0)
            self.fields[control] = label
            signal = control.currentIndexChanged if isinstance(control, QComboBox) else control.textChanged
            signal.connect(self._changed)
        self.file_picker = button("选择多个文件…", self.choose_files)
        fields.addWidget(self.file_picker, 12, 0)
        self.selection_count = text_label("", "muted")
        fields.addWidget(self.selection_count, 13, 0)
        fields.setRowStretch(14, 1)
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
        self.preview_view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.preview_view.customContextMenuRequested.connect(self._preview_menu)
        self.preview_view.doubleClicked.connect(self._open_preview)
        preview_panel = QWidget()
        preview = column(preview_panel)
        preview.addWidget(self.info)
        preview.addLayout(actions)
        preview.addWidget(self.preview_view, 1)
        self.workspace = _workspace(host, "batch_layout", preview_panel, parameters, "options", "操作范围与参数",
                                    panels, left=True)
        self.body.addWidget(self.workspace, 1)
        self._changed()

    def reset_layout(self):
        self.workspace.reset_layout()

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
        if self.dataset is None:
            return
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
        invalid = self._validation(action)
        self.info.setText(
            "打开数据集后可以生成批量预览。" if self.dataset is None else
            invalid if invalid else
            "类别表变更应用于整个数据集，需导出新副本。" if global_action else
            "生成预览后核对受影响的图片和框。默认使用副本保留源数据。"
        )
        if invalid:
            self.preview_button.setEnabled(False)

    def _validation(self, action):
        if self.dataset is None:
            return ""
        if action in {"reclassify", "merge_classes"} and self.source_class.currentData() == self.target_class.currentData():
            return "原类别和目标类别必须不同。"
        if action == "rename_class" and not self.new_name.text().strip():
            return "请填写新类别名称。"
        if action == "reorder_classes":
            try:
                numbers = self._parse_order()
            except ValueError:
                numbers = []
            if sorted(numbers) != list(range(len(self.dataset.classes))):
                return "请按新顺序填写全部原编号，每个编号仅出现一次。"
        return ""

    def _parse_order(self):
        return [int(item.strip()) for item in self.order.text().replace("，", ",").split(",")]

    def preview(self):
        action = self.action.currentData()
        dataset = self.dataset
        if dataset is None or self.host.busy or self._validation(action):
            return
        scopes = {"all": None, "filtered": tuple(self.host.annotation.visible_keys), "selected": self.selected_files}
        scope = scopes[self.scope.currentData()]
        if scope == ():
            self.host.notice("当前操作范围没有已选图片。")
            return
        source, target = self.source_class.currentData(), self.target_class.currentData()
        order = self._parse_order() if action == "reorder_classes" else None
        name = self.new_name.text().strip()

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

    def _open_preview(self, index):
        if index.isValid() and self.plan is not None:
            key = self.preview_model.rows[index.row()][0]
            if self.host.annotation.focus_sample(key):
                self.host.show_page("annotation")

    def _preview_menu(self, point):
        index = self.preview_view.indexAt(point)
        if not index.isValid() or self.plan is None:
            return
        key = self.preview_model.rows[index.row()][0]
        menu = QMenu(self.preview_view)
        menu.addAction("查看标注", lambda: self._open_preview(index))
        menu.addAction("复制图片路径", lambda: QApplication.clipboard().setText(str(key)))
        menu.exec(self.preview_view.viewport().mapToGlobal(point))


class SplitPage(Page):
    def __init__(self, host):
        super().__init__("数据集划分")
        self.host = host
        self.dataset = None
        self.plan = None
        self.manual_changes = set()
        panels = button("面板")
        self.header.addWidget(panels)
        inputs = card()
        layout = column(inputs, margins=(14, 12, 14, 12), spacing=9)
        values = QGridLayout()
        self.ratios = []
        for index, (name, default) in enumerate(zip(("训练集", "验证集", "测试集"), (80, 10, 10))):
            field = QSpinBox()
            field.setRange(0, 100)
            field.setSuffix(" %")
            field.setValue(default)
            field.setAccessibleName(name + "比例")
            field.valueChanged.connect(self._invalidate)
            self.ratios.append(field)
            row_number, col = divmod(index, 2)
            values.addWidget(text_label(name), 2 * row_number, col)
            values.addWidget(field, 2 * row_number + 1, col)
        self.seed = QSpinBox()
        self.seed.setRange(0, 2_147_483_647)
        self.seed.setValue(42)
        self.seed.setAccessibleName("随机种子")
        self.seed.valueChanged.connect(self._invalidate)
        values.addWidget(text_label("随机种子"), 2, 1)
        values.addWidget(self.seed, 3, 1)
        layout.addLayout(values)
        self.ratio_total = text_label("", "caption", wrap=True)
        layout.addWidget(self.ratio_total)
        self.include_unreviewed = checkbox("纳入尚未复核的无框图片", True)
        self.include_unreviewed.toggled.connect(self._invalidate)
        self.stratify = checkbox("按类别分层")
        self.stratify.toggled.connect(self._invalidate)
        self.group_path = QLineEdit()
        self.group_path.setReadOnly(True)
        self.group_path.setPlaceholderText("分组 CSV（可选，列名为 path 和 group）")
        self.group_path.setAccessibleName("分组 CSV 路径")
        self.group_path.textChanged.connect(self._invalidate)
        group = row()
        layout.addWidget(self.group_path)
        group.addWidget(button("选择 CSV", self._choose_groups))
        group.addWidget(button("清除", self.group_path.clear))
        group.addStretch()
        layout.addLayout(group)
        layout.addWidget(self.include_unreviewed)
        layout.addWidget(self.stratify)
        layout.addStretch()

        actions = row()
        self.preview_button = button("生成划分预览", self.preview, "primary")
        self.preview_button.setEnabled(False)
        self.export_button = button("导出数据集…", self._export)
        self.duplicates = button("检查跨集近重复", self.check_duplicates)
        actions.addWidget(self.preview_button)
        actions.addStretch()
        actions.addWidget(self.duplicates)
        actions.addWidget(self.export_button)
        self.caption = text_label("", "muted", wrap=True)
        self.summary_view, self.summary = table(("集合", "图片数", "占比", "框数", "覆盖类别", "已确认负样本"), stretch=4)
        self.summary_view.setMaximumHeight(139)
        self.summary_view.setItemDelegateForColumn(
            2, DistributionBars(self.summary_view, lambda: 1000, lambda value: round(float(value.rstrip("%")) * 10)))
        self.files_view, self.files = table(("图片", "集合", "组标识 / 排除原因"))
        self.files_view.setColumnWidth(2, 215)
        self.files_view.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.files_view.selectionModel().selectionChanged.connect(self._selection)
        self.files_view.doubleClicked.connect(self.open_selected)
        self.split_target = QComboBox()
        for split in SPLITS:
            self.split_target.addItem(SPLIT_NAMES[split], split)
        self.split_target.setCurrentIndex(self.split_target.findData("val"))
        self.move_button = button("调整选中项", self.move_selected)
        assignments = row()
        self.assignment_count = text_label("同组图片一并移动", "caption")
        assignments.addWidget(self.assignment_count, 1)
        assignments.addWidget(self.split_target)
        assignments.addWidget(self.move_button)
        preview_panel = QWidget()
        previews = column(preview_panel)
        previews.addLayout(actions)
        previews.addWidget(self.caption)
        previews.addWidget(self.summary_view)
        previews.addLayout(assignments)
        previews.addWidget(self.files_view, 1)
        self.workspace = _workspace(host, "split_layout", preview_panel, inputs, "options", "划分参数", panels, left=True)
        self.stack = AnimatedStack(motion_enabled=host.motion_enabled)
        self.stack.addWidget(self.workspace)
        self.similarities = SimilarityResults(host, ("图片 A", "集合 A", "图片 B", "集合 B", "哈希距离"), self._back)
        self.stack.addWidget(self.similarities)
        self.body.addWidget(self.stack, 1)
        self._invalidate()

    def reset_layout(self):
        self.workspace.reset_layout()

    def set_dataset(self, dataset):
        if self.dataset is not None and self.dataset.source != dataset.source:
            self.group_path.clear()
        self.dataset = dataset
        self.preview_button.setEnabled(True)
        self._invalidate()

    def _invalidate(self, *_):
        self.plan = None
        self.manual_changes.clear()
        ratios = tuple(field.value() for field in self.ratios)
        total = sum(ratios)
        valid = total == 100 and all(ratios[:2])
        self.preview_button.setEnabled(self.dataset is not None and valid)
        self.ratio_total.setText(f"合计 {total}% · 可生成预览" if valid else
                                 f"合计 {total}% · 需为 100%，且训练集、验证集须大于 0%。")
        self.export_button.setEnabled(False)
        self.duplicates.setEnabled(False)
        self.summary.set_rows([])
        self.files.set_rows([])
        self._selection()
        self._back()
        self.caption.setText("先打开数据集。" if self.dataset is None else "不需要测试集时，可填写 80 / 20 / 0。")

    def _choose_groups(self):
        path, _ = QFileDialog.getOpenFileName(self, "选择分组 CSV", "", "CSV (*.csv)")
        if path:
            self.group_path.setText(path)

    def preview(self):
        if self.dataset is None or self.host.busy or not self.preview_button.isEnabled():
            return
        ratios = tuple(field.value() for field in self.ratios)
        csv_path = self.group_path.text()
        dataset, seed, include = self.dataset, self.seed.value(), self.include_unreviewed.isChecked()
        stratify = self.stratify.isChecked()

        def run(progress, cancelled):
            groups = load_groups(Path(csv_path)) if csv_path else None
            return plan_split(dataset, ratios, seed, groups, include, stratify=stratify, cancelled=cancelled)

        self.host.start_job("生成划分预览", run, self._show_generated)

    def _show_generated(self, plan):
        self.manual_changes.clear()
        self._show_preview(plan)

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
        if self.manual_changes:
            notes.append(f"手动调整 {len(self.manual_changes):,} 张")
        self.caption.setText("。".join(notes + missing_classes) + "。")
        self.export_button.setEnabled(True)
        self.duplicates.setEnabled(True)
        self._selection()

    def _back(self):
        self.stack.setCurrentIndex(0)

    def _selection(self, *_):
        keys = self._selected_keys()
        self.move_button.setEnabled(bool(keys))
        self.assignment_count.setText(f"已选 {len(keys):,} 张 · 同组一并移动" if keys else "同组图片一并移动")

    def _selected_keys(self):
        if self.plan is None:
            return set()
        entries = self.plan.entries
        return {entries[index.row()].sample.key for index in self.files_view.selectionModel().selectedRows()
                if index.row() < len(entries)}

    def move_selected(self):
        if self.host.busy or self.plan is None:
            return
        selected = self._selected_keys()
        groups = {item.group for item in self.plan.entries if item.group and item.sample.key in selected}
        target = self.split_target.currentData()
        entries = []
        for item in self.plan.entries:
            if item.split != target and (item.sample.key in selected or item.group in groups):
                self.manual_changes.add(item.sample.key)
                item = Assignment(item.sample, target, item.group)
            entries.append(item)
        self._show_preview(SplitPlan(tuple(entries), self.plan.excluded, self.plan.missing_groups))

    def open_selected(self, index):
        if self.plan is not None and not self.host.busy and 0 <= index.row() < len(self.plan.entries):
            sample = self.plan.entries[index.row()].sample
            if self.host.annotation.focus_sample(sample.key):
                self.host.show_page("annotation")

    def check_duplicates(self):
        if self.plan is None or self.host.busy:
            return
        entries = self.plan.entries

        def work(progress, cancelled):
            return find_split_duplicates(entries, progress=progress, cancelled=cancelled)

        self.host.start_job("检查跨集近重复", work, self._show_duplicates)

    def _show_duplicates(self, result):
        pairs, _, _ = result
        rows = ((a.sample.key, SPLIT_NAMES[a.split], b.sample.key, SPLIT_NAMES[b.split], distance)
                for a, b, distance in pairs)
        self.similarities.show_pairs(result, rows, lambda entry: entry.sample.key, lambda entry: entry.sample)
        self.stack.setCurrentWidget(self.similarities)

    def _export(self):
        if self.plan is not None:
            self.host.save_split(self.plan)
