"""Sample filtering and manual annotation workspace."""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import replace
from functools import partial

from PyQt6.QtCore import (
    QAbstractListModel, QByteArray, QModelIndex, QObject, QRunnable, QSize,
    QSignalBlocker, Qt, QThreadPool, QTimer, pyqtSignal, pyqtSlot,
)
from PyQt6.QtGui import QIcon, QImageReader, QPixmap, QShortcut, QTextCursor
from PyQt6.QtWidgets import (
    QApplication, QComboBox, QDockWidget, QLineEdit, QListView, QMainWindow, QMenu, QMessageBox,
    QPlainTextEdit, QWidget,
)

from .annotation_preferences import shortcut_key
from .canvas import Canvas
from .common import (
    ISSUE_NAMES, LABEL_NAMES, SPLIT_NAMES, Page, button, card, checkbox, column, row, table,
    text_label,
)


class ThumbnailSignals(QObject):
    loaded = pyqtSignal(object, object)


class Thumbnail(QRunnable):
    def __init__(self, key, path, signals, bounds=QSize(84, 64)):
        super().__init__()
        self.key, self.path, self.signals = key, path, signals
        self.bounds = bounds

    def run(self):
        reader = QImageReader(str(self.path))
        reader.setAutoTransform(True)
        size = reader.size()
        if size.isValid():
            reader.setScaledSize(size.scaled(self.bounds, Qt.AspectRatioMode.KeepAspectRatio))
        self.signals.loaded.emit(self.key, reader.read())


class SampleList(QAbstractListModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.samples = []
        self.by_thumbnail = {}
        self.cache = OrderedDict()
        self.pending = set()
        self.signals = ThumbnailSignals()
        self.signals.loaded.connect(self._loaded)

    def set_samples(self, samples):
        self.beginResetModel()
        self.samples = list(samples)
        self.by_thumbnail = {self._thumbnail_key(sample): index for index, sample in enumerate(self.samples)}
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.samples)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        sample = self.samples[index.row()]
        if role == Qt.ItemDataRole.DisplayRole:
            state = "已确认负样本" if sample.negative else LABEL_NAMES[sample.label_state]
            issue_text = f" · {len(sample.issues)} 个问题" if sample.issues else ""
            return f"{sample.image_path.name}\n{len(sample.boxes)} 框 · {state}{issue_text}"
        if role == Qt.ItemDataRole.ToolTipRole:
            return sample.key
        if role == Qt.ItemDataRole.DecorationRole and sample.image_size:
            key = self._thumbnail_key(sample)
            if key in self.cache:
                self.cache.move_to_end(key)
                return self.cache[key]
            if key not in self.pending:
                self.pending.add(key)
                QThreadPool.globalInstance().start(Thumbnail(key, sample.image_path, self.signals))
        if role == Qt.ItemDataRole.SizeHintRole:
            return QSize(145, 54)
        return None

    @staticmethod
    def _thumbnail_key(sample):
        return str(sample.image_path), sample.image_signature

    @pyqtSlot(object, object)
    def _loaded(self, key, image):
        self.pending.discard(key)
        self.cache[key] = QIcon() if image.isNull() else QIcon(QPixmap.fromImage(image))
        if len(self.cache) > 192:
            self.cache.popitem(last=False)
        position = self.by_thumbnail.get(key)
        if position is not None:
            index = self.index(position)
            self.dataChanged.emit(index, index, [Qt.ItemDataRole.DecorationRole])


class DockWorkspace(QMainWindow):
    def __init__(self, host, layout_key):
        super().__init__(host, Qt.WindowType.Widget)
        self.host = host
        self.layout_key = layout_key
        self.panels = []
        self._floating_to_show = []
        self._initial = True
        self.setDockNestingEnabled(True)
        self.setAnimated(False)

    def add_panel(self, name, title, widget, area, width):
        dock = QDockWidget(title, self)
        dock.setObjectName(name)
        dock.setAttribute(Qt.WidgetAttribute.WA_WindowPropagation)
        dock.setWidget(widget)
        self.addDockWidget(area, dock)
        self.panels.append((dock, area, width))
        return dock

    def panel_menu(self, parent=None):
        menu = QMenu(parent or self)
        for dock, _, _ in self.panels:
            menu.addAction(dock.toggleViewAction())
        menu.addSeparator()
        menu.addAction("恢复默认布局", self.reset_layout)
        return menu

    def reset_layout(self):
        self._initial = False
        self._floating_to_show.clear()
        for dock, area, _ in self.panels:
            dock.setFloating(False)
            self.removeDockWidget(dock)
            self.addDockWidget(area, dock)
            dock.show()
        self._default_sizes()
        self.host.settings.pop(self.layout_key, None)
        self.host.save_settings()

    def _default_sizes(self, saved=None):
        sides = []
        for dock, area, width in self.panels:
            if area not in (Qt.DockWidgetArea.LeftDockWidgetArea, Qt.DockWidgetArea.RightDockWidgetArea):
                continue
            panel = saved.get(dock.objectName(), {}) if isinstance(saved, dict) else {}
            if isinstance(panel, dict):
                stored_width = panel.get("logical_width")
                if isinstance(stored_width, int) and 140 <= stored_width <= 650:
                    width = stored_width
                if panel.get("state") == "hidden":
                    dock.hide()
            sides.append((dock, width))
        if sides:
            docks, widths = zip(*sides)
            self.resizeDocks(list(docks), list(widths), Qt.Orientation.Horizontal)

    def showEvent(self, event):
        super().showEvent(event)
        if self._initial:
            self._initial = False
            state = self.host.settings.get(self.layout_key)
            if not isinstance(state, str) or not self.restoreState(QByteArray.fromBase64(state.encode()), 1):
                self._default_sizes(state)
        for dock in self._floating_to_show:
            dock.show()
        self._floating_to_show.clear()

    def hideEvent(self, event):
        if not self._initial:
            state = bytes(self.saveState(1).toBase64()).decode("ascii")
            if state != self.host.settings.get(self.layout_key):
                self.host.settings[self.layout_key] = state
                self.host.save_settings()
            self._floating_to_show = [dock for dock, _, _ in self.panels if dock.isFloating() and not dock.isHidden()]
            for dock in self._floating_to_show:
                dock.hide()
        super().hideEvent(event)


class AnnotationPage(Page):
    def __init__(self, host):
        super().__init__("手工标注")
        self.host = host
        self.dataset = None
        self.current_sample = None
        self.boxes = ()
        self.undo_history = []
        self.dirty = False
        self.filter_updates = False
        self.updating_selection = False
        self.visible_keys = {}
        self._sample_index = {}
        self._filter_timer = QTimer(self, interval=130, singleShot=True)
        self._filter_timer.timeout.connect(self._filter)
        self._saving_path = self._saved_path = None
        self.host.jobs.settled.connect(self._save_settled)

        self.return_button = button("返回评估", lambda: self.host.return_to_evaluation())
        self.return_button.hide()
        self.header.addWidget(self.return_button)
        self.previous_button = button("上一张", partial(self._step, -1))
        self.next_button = button("下一张", partial(self._step, 1))
        self.fit_button = button("适应窗口")
        self.save_button = button("保存标注", self.save, "primary")
        for control in (self.previous_button, self.next_button, self.fit_button, self.save_button):
            self.header.addWidget(control)

        bar = row(spacing=8)
        self.draw_button = button("绘制矩形框")
        self.draw_button.setCheckable(True)
        self.draw_class = QComboBox()
        self.draw_class.setAccessibleName("新框类别")
        self.box_visibility = checkbox("显示标注框", True)
        self.undo_button = button("撤销", self.undo)
        self.panels_button = button("面板")
        bar.addWidget(self.draw_button)
        bar.addWidget(self.draw_class)
        bar.addWidget(self.box_visibility)
        bar.addWidget(self.undo_button)
        bar.addStretch()
        bar.addWidget(self.panels_button)
        self.body.addLayout(bar)
        self.save_state = card()
        save_state_layout = row(self.save_state, margins=(10, 2, 10, 2))
        self.unsaved_label = text_label("标注有未保存的修改", "warning")
        self.saving_label = text_label("正在保存标注…", "muted")
        self.saved_label = text_label("✓ 标注已保存", "success")
        self.discard_button = button("放弃修改…", self.discard_if_confirmed, "flat")
        for label in (self.unsaved_label, self.saving_label, self.saved_label):
            save_state_layout.addWidget(label, 1)
        save_state_layout.addWidget(self.discard_button)
        self.body.addWidget(self.save_state)
        self.save_state.hide()

        self.workspace = DockWorkspace(host, "annotation_layout")
        self.sample_dock = self.workspace.add_panel("samples", "图片样本", self._sample_panel(),
                                                    Qt.DockWidgetArea.LeftDockWidgetArea, 220)
        self.canvas = Canvas(minimap=True)
        self.workspace.setCentralWidget(self.canvas)
        self.property_dock = self.workspace.add_panel("properties", "标注属性", self._property_panel(),
                                                      Qt.DockWidgetArea.RightDockWidgetArea, 226)
        self.panels_button.setMenu(self.workspace.panel_menu(self.panels_button))
        self.body.addWidget(self.workspace, 1)
        self.sample_status = text_label("", "caption")
        self.body.addWidget(self.sample_status)

        self.fit_button.clicked.connect(self.canvas.fit)
        self.draw_button.toggled.connect(self._draw_mode)
        self.draw_class.currentIndexChanged.connect(self._draw_mode)
        self.box_visibility.toggled.connect(self.canvas.set_boxes_visible)
        self.canvas.selection_changed.connect(self._canvas_selected)
        self.canvas.boxes_changed.connect(self._record_boxes)
        self.shortcuts = {}
        for key, control in {
            "save": self.save_button, "undo": self.undo_button, "previous": self.previous_button,
            "next": self.next_button, "draw": self.draw_button, "fit": self.fit_button,
            "boxes": self.box_visibility, "delete": self.delete_button,
        }.items():
            self.shortcuts[key] = []
            for host in (self, self.sample_dock, self.property_dock):
                shortcut = QShortcut(host)
                shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
                shortcut.activated.connect(control.click)
                if isinstance(host, QDockWidget):
                    shortcut.setEnabled(host.isFloating())
                    host.topLevelChanged.connect(shortcut.setEnabled)
                self.shortcuts[key].append(shortcut)
        self.apply_preferences()
        self._load(None)

    def apply_preferences(self):
        self.canvas.apply_settings(self.host.settings)
        for key, bindings in self.shortcuts.items():
            for shortcut in bindings:
                shortcut.setKey(shortcut_key(self.host.settings, key))

    def reset_layout(self):
        self.workspace.reset_layout()

    def _sample_panel(self):
        panel = QWidget()
        panel.setMinimumWidth(168)
        layout = column(panel, margins=(8, 8, 8, 8))
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索图片路径")
        self.search.setClearButtonEnabled(True)
        self.search.setAccessibleName("搜索图片路径")
        layout.addWidget(self.search)
        controls = (("所有划分", SPLIT_NAMES), ("所有类别", {}), ("所有标签状态", {
            **LABEL_NAMES, "negative": "已确认负样本", "issues": "有质检问题",
        }))
        self.filter_split, self.filter_class, self.filter_state = [QComboBox() for _ in controls]
        for widget, (label, options) in zip(
            (self.filter_split, self.filter_class, self.filter_state), controls
        ):
            widget.setAccessibleName(label)
            widget.addItem(label, None)
            for key, name in options.items():
                widget.addItem(name, key)
            layout.addWidget(widget)
            widget.currentIndexChanged.connect(self._schedule_filter)
        self.search.textChanged.connect(self._schedule_filter)
        self.samples_view = QListView()
        self.samples_view.setAccessibleName("图片样本")
        self.samples_view.setIconSize(QSize(42, 34))
        self.samples_view.setUniformItemSizes(True)
        self.samples_model = SampleList(self.samples_view)
        self.samples_view.setModel(self.samples_model)
        self.samples_view.selectionModel().currentChanged.connect(self._sample_selected)
        self.samples_view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.samples_view.customContextMenuRequested.connect(self._sample_menu)
        layout.addWidget(self.samples_view, 1)
        summary = row()
        self.count = text_label("", "caption", wrap=True)
        self.clear_filters = button("清除", self._clear_filters, "flat")
        summary.addWidget(self.count, 1)
        summary.addWidget(self.clear_filters)
        layout.addLayout(summary)
        return panel

    def _clear_filters(self):
        self.filter_updates = True
        self._reset_filters()
        self.filter_updates = False
        self._filter()

    def _sample_menu(self, point):
        index = self.samples_view.indexAt(point)
        if not index.isValid():
            return
        sample = self.samples_model.samples[index.row()]
        menu = QMenu(self.samples_view)
        menu.addAction("打开标注", lambda: self._choose(sample))
        menu.addAction("复制图片路径", lambda: QApplication.clipboard().setText(str(sample.image_path)))
        menu.exec(self.samples_view.viewport().mapToGlobal(point))

    def _property_panel(self):
        self.properties_panel = card()
        self.properties_panel.setMinimumWidth(196)
        layout = column(self.properties_panel, margins=(9, 10, 9, 10), spacing=6)
        self.box_view, self.box_model = table(("#", "类别"), stretch=1)
        self.box_view.setColumnWidth(0, 38)
        self.box_view.setAccessibleName("当前检测框")
        self.box_view.selectionModel().currentChanged.connect(self._table_selected)
        layout.addWidget(self.box_view, 2)
        self.edit_class = QComboBox()
        self.edit_class.setAccessibleName("当前框类别")
        self.edit_class.activated.connect(self._modify_class)
        layout.addWidget(self.edit_class)
        self.coordinate_text = text_label("", "caption", wrap=True)
        layout.addWidget(self.coordinate_text)
        self.delete_button = button("删除选中框", self._delete, "danger")
        layout.addWidget(self.delete_button)
        self.negative_button = button("确认为负样本", self._toggle_negative)
        layout.addWidget(self.negative_button)
        self.issues = QPlainTextEdit()
        self.issues.setReadOnly(True)
        self.issues.setAccessibleName("当前图片的质检问题")
        self.issues.setMinimumHeight(65)
        layout.addWidget(self.issues, 1)
        return self.properties_panel

    def set_dataset(self, dataset, focus_key=None):
        old = self.current_sample.key if self.current_sample is not None else None
        source_changed = self.dataset is None or dataset is None or self.dataset.source != dataset.source
        keep_class = self.filter_class.currentData()
        draw_class = self.draw_class.currentData()
        self.dataset = dataset
        self._sample_index = {sample.key: sample for sample in dataset.samples} if dataset else {}
        self.filter_updates = True
        if source_changed:
            self._reset_filters()
        for combo in (self.filter_class, self.draw_class, self.edit_class):
            combo.clear()
        self.filter_class.addItem("所有类别", None)
        for index, name in enumerate(dataset.classes if dataset else ()):
            for combo in (self.filter_class, self.draw_class, self.edit_class):
                combo.addItem(f"{index} · {name}", index)
        if not source_changed and keep_class is not None:
            self.filter_class.setCurrentIndex(max(0, self.filter_class.findData(keep_class)))
        if not source_changed and draw_class is not None:
            self.draw_class.setCurrentIndex(max(0, self.draw_class.findData(draw_class)))
        self.filter_updates = False
        self.dirty = False
        self._filter(preferred=focus_key or (old if not source_changed else None), force=True)

    def _reset_filters(self):
        self.search.clear()
        for widget in (self.filter_split, self.filter_class, self.filter_state):
            widget.setCurrentIndex(0)

    def _schedule_filter(self):
        if not self.filter_updates:
            self._filter_timer.start()

    def _filter(self, *_args, preferred=None, force=False):
        self._filter_timer.stop()
        if self.filter_updates:
            return
        state, split, class_id = self.filter_state.currentData(), self.filter_split.currentData(), self.filter_class.currentData()
        query = self.search.text().strip().casefold()
        samples = [
            sample for sample in self._sample_index.values()
            if (split is None or split == sample.split)
            and (class_id is None or any(box.class_id == class_id for box in sample.boxes))
            and (state is None or (state == "negative" and sample.negative) or
                 (state == "issues" and sample.issues) or state == sample.label_state)
            and query in sample.key.casefold()
        ]
        self.filter_updates = True
        try:
            self.samples_model.set_samples(samples)
            self.visible_keys = {sample.key: index for index, sample in enumerate(samples)}
            has_filters = bool(query or any(value is not None for value in (state, split, class_id)))
            total = len(self._sample_index)
            self.clear_filters.setVisible(has_filters)
            self.count.setText(f"显示 {len(samples):,} / {total:,} 张" if samples or not has_filters else
                               f"无匹配 · {total:,} 张可筛选")
            old = self.current_sample.key if self.current_sample is not None else None
            target = preferred or old
            if force and preferred and preferred not in self.visible_keys:
                if preferred in self._sample_index:
                    self._reset_filters()
                    self.filter_updates = False
                    return self._filter(preferred=preferred, force=True)
            index = self.visible_keys.get(target)
            if index is None and samples and (force or not self.dirty):
                index = 0
            self._select_index(index)
            if force or not self.dirty:
                chosen = samples[index] if index is not None else None
                if force or chosen is not self.current_sample:
                    self._load(chosen)
        finally:
            self.filter_updates = False
        self._buttons()

    def _select_index(self, index):
        with QSignalBlocker(self.samples_view.selectionModel()):
            if index is None:
                self.samples_view.selectionModel().clear()
            else:
                item = self.samples_model.index(index)
                self.samples_view.setCurrentIndex(item)
                self.samples_view.scrollTo(item)

    def _sample_selected(self, index, previous):
        if not self.filter_updates and index.isValid():
            self._choose(self.samples_model.samples[index.row()])

    def focus_sample(self, key, line=None):
        sample = self._sample_index.get(key)
        if sample is None or not self._choose(sample):
            return False
        if sample.key not in self.visible_keys:
            self.filter_updates = True
            self._reset_filters()
            self.filter_updates = False
            self._filter(preferred=sample.key)
        if line is not None:
            self.issues.moveCursor(QTextCursor.MoveOperation.Start)
            self.issues.find(f"第 {line} 行")
        return True

    def _choose(self, sample):
        if sample is self.current_sample:
            return True
        current = self.current_sample.key if self.current_sample is not None else None
        if self.host.busy:
            self._select_index(self.visible_keys.get(current))
            return False
        if self.dirty:
            choice = QMessageBox.question(
                self, "保存标注修改", "当前图片有未保存的修改。",
                QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Save,
            )
            if choice != QMessageBox.StandardButton.Discard:
                self._select_index(self.visible_keys.get(current))
                if choice == QMessageBox.StandardButton.Save:
                    self.save(focus_key=sample.key)
                return False
        self._select_index(self.visible_keys.get(sample.key))
        self._load(sample)
        return True

    def _step(self, direction):
        current = self.current_sample.key if self.current_sample is not None else None
        position = self.visible_keys.get(current, -1) + direction
        if 0 <= position < len(self.samples_model.samples):
            self._choose(self.samples_model.samples[position])

    def discard_if_confirmed(self):
        if not self.dirty:
            return True
        choice = QMessageBox.question(
            self, "未保存的标注", "放弃当前未保存的标注修改？",
            QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if choice != QMessageBox.StandardButton.Discard:
            return False
        self._load(self.current_sample)
        return True

    def _load(self, sample):
        self.current_sample = sample
        self.dirty = False
        self.undo_history.clear()
        boxes = sample.boxes if sample is not None else ()
        self.draw_button.setChecked(False)
        classes = self.dataset.classes if self.dataset else ()
        self.canvas.set_image(sample.image_path if sample and sample.image_size else None, classes)
        if not self.canvas.has_image:
            self.canvas.set_empty_message("图片无法读取。" if sample else "当前筛选下没有图片。" if self.dataset else "打开数据集后可查看和绘制标注。")
        self._display_boxes(boxes)
        self.canvas.select(-1)
        description = []
        if sample is not None:
            description = [
                f"第 {issue.line} 行 · {issue.message}" if issue.line is not None else
                f"{ISSUE_NAMES.get(issue.code, issue.code)} · {issue.message}"
                for issue in sample.issues
            ]
        self.issues.setPlainText("\n".join(description) if description else "无质检问题" if sample else "")
        self._buttons()

    def _editable(self):
        sample = self.current_sample
        return self.canvas.has_image and sample is not None and not any(
            issue.code in ("pair_collision", "read_only_label") for issue in sample.issues
        )

    def _buttons(self):
        sample = self.current_sample
        position = self.visible_keys.get(sample.key, -1) if sample else -1
        self.previous_button.setEnabled(position > 0)
        self.next_button.setEnabled(position + 1 < len(self.visible_keys))
        self.fit_button.setEnabled(self.canvas.has_image)
        self.draw_button.setEnabled(self._editable() and self.draw_class.count() > 0)
        self.draw_class.setEnabled(self.draw_button.isEnabled())
        self.canvas.read_only = not self._editable()
        self.undo_button.setEnabled(bool(self.undo_history))
        self.save_button.setEnabled(self._editable() and (self.dirty or (sample and sample.label_state == "invalid")))
        self.negative_button.setEnabled(
            bool(self.canvas.has_image and sample and sample.label_state in ("empty", "missing")
                 and not self.dirty and all(issue.code != "pair_collision" for issue in sample.issues))
        )
        self.negative_button.setText("取消负样本确认" if sample and sample.negative else "确认为负样本")
        self._refresh_properties(self.canvas.selected)
        if sample:
            dimensions = " × ".join(map(str, sample.image_size)) if sample.image_size else "无法读取"
            title = f"{sample.key}  ·  {dimensions}  ·  {len(self.boxes)} 个框"
            self.sample_status.setText(title)
            self.sample_status.setToolTip(str(sample.image_path))
        else:
            self.sample_status.clear()
        saving = sample is not None and self._saving_path == sample.image_path
        saved = sample is not None and self._saved_path == sample.image_path and not self.dirty and not saving
        self.unsaved_label.setVisible(self.dirty and not saving)
        self.saved_label.setVisible(saved)
        self.saving_label.setVisible(saving)
        self.discard_button.setVisible(self.dirty and not saving)
        self.save_state.setVisible(self.dirty or saving or saved)

    def _display_boxes(self, boxes):
        self.boxes = tuple(boxes)
        self.canvas.set_boxes(self.boxes)
        self.updating_selection = True
        self.box_model.set_rows((index + 1, self.dataset.classes[box.class_id]) for index, box in enumerate(self.boxes))
        self.updating_selection = False
        self._canvas_selected(self.canvas.selected)

    def _record_boxes(self, boxes):
        boxes = tuple(boxes)
        if boxes != self.boxes:
            self.undo_history.append(self.boxes)
            self._display_boxes(boxes)
            self.dirty = boxes != self.current_sample.boxes
            self._buttons()

    def _draw_mode(self, *_):
        enabled = self.draw_button.isChecked() and self._editable()
        if enabled:
            self.box_visibility.setChecked(True)
        self.canvas.set_draw_class(self.draw_class.currentData() if enabled else None)

    def _table_selected(self, index, previous):
        if not self.updating_selection:
            self.canvas.select(index.row() if index.isValid() else -1)

    def _canvas_selected(self, index):
        with QSignalBlocker(self.box_view.selectionModel()):
            if 0 <= index < len(self.boxes):
                self.box_view.setCurrentIndex(self.box_model.index(index, 0))
            else:
                self.box_view.selectionModel().clear()
        self._refresh_properties(index)

    def _refresh_properties(self, index):
        valid = 0 <= index < len(self.boxes)
        self.edit_class.setEnabled(valid and self._editable())
        self.delete_button.setEnabled(valid and self._editable())
        if valid:
            box = self.boxes[index]
            self.edit_class.setCurrentIndex(box.class_id)
            self.coordinate_text.setText(f"中心 {box.cx:.3f}, {box.cy:.3f}\n宽高 {box.width:.3f}, {box.height:.3f}")
        else:
            self.coordinate_text.setText("选择检测框查看坐标。")

    def _modify_class(self, class_id):
        index = self.canvas.selected
        if 0 <= index < len(self.boxes) and self._editable():
            boxes = list(self.boxes)
            boxes[index] = replace(boxes[index], class_id=class_id)
            self._record_boxes(boxes)

    def _delete(self):
        index = self.canvas.selected
        if 0 <= index < len(self.boxes) and self._editable():
            self.canvas.select(-1)
            self._record_boxes(self.boxes[:index] + self.boxes[index + 1:])

    def _toggle_negative(self):
        if not self.host.busy and self.negative_button.isEnabled():
            self.host.review_negative(self.current_sample, not self.current_sample.negative)

    def undo(self):
        if self.undo_history:
            self._display_boxes(self.undo_history.pop())
            self.dirty = self.boxes != self.current_sample.boxes
            self._buttons()

    def save(self, *, focus_key=None):
        if self.host.busy or not self.save_button.isEnabled():
            return False
        resolve_invalid = self.current_sample.label_state == "invalid"
        if resolve_invalid:
            answer = QMessageBox.question(
                self, "处理异常标签", "保存将用画布上的框重写标签文件。无法解析的行将被删除。",
                QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            if answer != QMessageBox.StandardButton.Save:
                return False
        if self.host.save_annotation(self.current_sample, self.boxes, resolve_invalid, focus_key=focus_key):
            self._saving_path = self.current_sample.image_path
            self._buttons()
            return True
        return False

    def _save_settled(self, status, _value):
        if self._saving_path is None:
            return
        self._saved_path = self._saving_path if status == "success" else None
        self._saving_path = None
        self._buttons()
