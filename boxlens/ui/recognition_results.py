"""Filter batch recognition results and inspect images in the same page."""

from collections import defaultdict
from itertools import chain, islice

from PIL import Image
from PIL.ImageQt import toqpixmap
from PyQt6.QtCore import QItemSelectionModel, QSize, Qt, QTimer
from PyQt6.QtGui import QIcon, QKeySequence, QPainter, QPixmap, QShortcut, QTransform
from PyQt6.QtWidgets import (
    QComboBox, QFrame, QGraphicsScene, QGraphicsView, QLineEdit, QListView, QListWidget,
    QListWidgetItem, QSizePolicy, QStackedWidget, QWidget,
)

from .common import button, column, row, table, text_label
from .motion import AnimatedStack, Snapshot, animation


_VIEWS = ("缩略图", "列表", "详细信息", "小图标", "大图标", "分类")
_THUMBNAILS = {"缩略图": 120, "小图标": 84, "大图标": 165, "分类": 120}
_STATES = ("全部状态", "有目标", "无目标", "失败")
_PAGE_SIZE = 48


def pil_pixmap(image):
    return toqpixmap(image)


class ImageViewer(QGraphicsView):
    def __init__(self):
        super().__init__()
        self.setScene(QGraphicsScene(self))
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self._pixmap = None
        self._fit = True
        self._reveal = animation(self, self._zoom_step, 135)
        self._reveal.finished.connect(self.fit)

    def show_image(self, pixmap):
        self.scene().clear()
        self._pixmap = self.scene().addPixmap(pixmap) if not pixmap.isNull() else None
        if self._pixmap is None:
            self.scene().setSceneRect(0, 0, 0, 0)
        else:
            self.scene().setSceneRect(self._pixmap.boundingRect())
        self.fit()

    def fit(self):
        self._reveal.stop()
        self._fit = True
        self.resetTransform()
        if self._pixmap is not None:
            self.fitInView(self._pixmap, Qt.AspectRatioMode.KeepAspectRatio)

    def zoom_to_actual(self):
        self._reveal.stop()
        self._fit = False
        self.resetTransform()

    def reveal(self):
        if self._pixmap is not None:
            self.fit()
            self._fit_scale = self.transform().m11()
            self._reveal.start()

    def _zoom_step(self, step):
        scale = self._fit_scale * (.94 + .06 * step)
        self.setTransform(QTransform.fromScale(scale, scale))
        self.centerOn(self.sceneRect().center())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._fit:
            self.fit()

    def wheelEvent(self, event):
        if self._pixmap is None or not event.angleDelta().y():
            super().wheelEvent(event)
            return
        self._reveal.stop()
        factor = 1.18 ** (event.angleDelta().y() / 120)
        current = self.transform().m11()
        if min(.025, current) <= current * factor <= max(24, current):
            self._fit = False
            self.scale(factor, factor)
        event.accept()


class _ThumbnailList(QListWidget):
    def __init__(self):
        super().__init__()
        self.setViewMode(QListView.ViewMode.IconMode)
        self.setMovement(QListView.Movement.Static)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setWrapping(True)
        self.setUniformItemSizes(True)
        self.setWordWrap(True)
        self.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.zoom = 0
        self.base_size = 120

    def set_thumbnail_size(self, size):
        self.base_size = size
        width = max(64, min(250, size + self.zoom))
        height = round(width * .72)
        self.setIconSize(QSize(width - 10, height))
        self.setGridSize(QSize(width + 10, height + 50))

    def wheelEvent(self, event):
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier and event.angleDelta().y():
            size = self.iconSize().width() + 10
            amount = 16 if event.angleDelta().y() > 0 else -16
            self.zoom = max(64, min(250, size + amount)) - self.base_size
            self.set_thumbnail_size(self.base_size)
            event.accept()
        else:
            super().wheelEvent(event)


class RecognitionResults(QWidget):
    def __init__(self, *, motion_enabled=lambda: False):
        super().__init__()
        self.motion_enabled = motion_enabled
        self._reflow = self._reflow_layer = None
        self._items = []
        self._names = {}
        self._matched = []
        self._groups = defaultdict(list)
        self._positions = {}
        self._selection = None
        self._page = 0
        self._page_indices = []
        self._filters = ("", _STATES[0], None)
        self._filter_timer = QTimer(self, interval=130, singleShot=True)
        self._filter_timer.timeout.connect(self._change_filters)
        self._render_timer = QTimer(self, interval=50, singleShot=True)
        self._render_timer.timeout.connect(self._render)
        self._build_gallery()
        self._build_viewer()
        layout = column(self)
        self._stack = AnimatedStack(motion_enabled=self.motion_enabled)
        layout.addWidget(self._stack)
        self._stack.addWidget(self._browser)
        self._stack.addWidget(self._viewer_page)
        self.reset({})

    def _build_gallery(self):
        self._browser = QWidget()
        body = column(self._browser)
        controls = row()
        self.view = QComboBox()
        self.view.addItems(_VIEWS)
        self.view.currentTextChanged.connect(self._change_view)
        controls.addWidget(self.view)
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索文件名或类别")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(lambda: self._filter_timer.start())
        controls.addWidget(self.search, 1)
        self.status_filter = QComboBox()
        self.status_filter.addItems(_STATES)
        self.status_filter.currentIndexChanged.connect(self._change_filters)
        controls.addWidget(self.status_filter)
        self.class_filter = QComboBox()
        self.class_filter.currentIndexChanged.connect(self._change_filters)
        controls.addWidget(self.class_filter)
        self.clear_filters = button("清除", self._clear_filters, "flat")
        controls.addWidget(self.clear_filters)
        body.addLayout(controls)

        self._content = AnimatedStack(motion_enabled=self.motion_enabled)
        self._empty_page = QWidget()
        empty = column(self._empty_page, margins=(10, 10, 10, 10), spacing=10)
        empty.addStretch(1)
        self._empty = text_label("识别图片后在此查看结果。", "muted", wrap=True)
        self._empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty.addWidget(self._empty)
        self.reset_empty = button("清除筛选", self._clear_filters)
        empty.addWidget(self.reset_empty, 0, Qt.AlignmentFlag.AlignHCenter)
        empty.addStretch(1)
        self._content.addWidget(self._empty_page)
        self.thumbnails = _ThumbnailList()
        self.thumbnails.currentItemChanged.connect(self._select_thumbnail)
        self.thumbnails.itemActivated.connect(self._open_viewer)
        self._content.addWidget(self.thumbnails)
        self.table, self._table_model = table(("文件", "目标", "状态", "耗时", "类别"))
        for column_index, width in ((1, 54), (2, 67), (3, 84), (4, 112)):
            self.table.setColumnWidth(column_index, width)
        self.table.selectionModel().currentRowChanged.connect(self._select_row)
        self.table.activated.connect(self._open_viewer)
        self._content.addWidget(self.table)
        body.addWidget(self._content, 1)
        footer = row()
        self.count = text_label(role="muted")
        footer.addWidget(self.count, 1)
        self.open_preview = button("放大预览", self._open_viewer)
        footer.addWidget(self.open_preview)
        self.previous = button("上一页", lambda: self._change_page(-1))
        self.next = button("下一页", lambda: self._change_page(1))
        footer.addWidget(self.previous)
        footer.addWidget(self.next)
        body.addLayout(footer)
        self.detail = text_label(role="muted", wrap=True)
        body.addWidget(self.detail)

    def _build_viewer(self):
        self._viewer_page = QWidget()
        body = column(self._viewer_page)
        controls = row()
        controls.addWidget(button("返回结果", self._close_viewer))
        self._viewer_title = text_label(role="section")
        self._viewer_title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        controls.addWidget(self._viewer_title, 1)
        controls.addWidget(button("上一张", lambda: self._move_selection(-1)))
        controls.addWidget(button("下一张", lambda: self._move_selection(1)))
        self._viewer = ImageViewer()
        controls.addWidget(button("适应窗口", self._viewer.fit))
        controls.addWidget(button("原始大小", self._viewer.zoom_to_actual))
        body.addLayout(controls)
        self._viewer_display = QStackedWidget()
        self._viewer_display.addWidget(self._viewer)
        self._viewer_message = text_label(role="muted", wrap=True)
        self._viewer_message.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._viewer_display.addWidget(self._viewer_message)
        body.addWidget(self._viewer_display, 1)
        for key, callback in (("Escape", self._close_viewer), ("Left", lambda: self._move_selection(-1)),
                              ("Right", lambda: self._move_selection(1))):
            shortcut = QShortcut(QKeySequence(key), self._viewer_page)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(callback)

    def reset(self, names):
        self._close_viewer()
        self._items.clear()
        self._selection = None
        self._names = dict(names)
        self._sync_class_filter()
        self._clear_filters()

    def add_results(self, items):
        old_count = len(self._names)
        for item in items:
            self._items.append(item)
            for detection in item.detections:
                self._names.setdefault(detection.class_id, detection.label)
            self._index_result(len(self._items) - 1, item)
        if len(self._names) != old_count:
            self._sync_class_filter()
        if not self._render_timer.isActive():
            self._render_timer.start()

    def finish(self):
        if self._filter_timer.isActive():
            self._change_filters()
        self._render_timer.stop()
        self._render()

    def _sync_class_filter(self):
        current = self.class_filter.currentData()
        self.class_filter.blockSignals(True)
        self.class_filter.clear()
        self.class_filter.addItem("全部类别")
        for class_id, name in sorted(self._names.items()):
            self.class_filter.addItem(f"{class_id} · {name}", class_id)
        self.class_filter.setCurrentIndex(max(0, self.class_filter.findData(current)))
        self.class_filter.blockSignals(False)

    @staticmethod
    def _item_status(item):
        return "失败" if item.error else "有目标" if item.detections else "无目标"

    def _index_result(self, index, item):
        query, status, class_id = self._filters
        current = self._item_status(item)
        if status != _STATES[0] and status != current:
            return
        if class_id is not None and all(detection.class_id != class_id for detection in item.detections):
            return
        if (query and query not in item.path.name.casefold()
                and all(query not in detection.label.casefold() for detection in item.detections)):
            return
        group = min(detection.class_id for detection in item.detections) if current == "有目标" else current
        self._positions[index] = (len(self._matched), group, len(self._groups[group]))
        self._matched.append(index)
        self._groups[group].append(index)

    def _clear_filters(self):
        for control in (self.search, self.status_filter, self.class_filter):
            control.blockSignals(True)
        self.search.clear()
        self.status_filter.setCurrentIndex(0)
        self.class_filter.setCurrentIndex(0)
        for control in (self.search, self.status_filter, self.class_filter):
            control.blockSignals(False)
        self._change_filters()

    def _change_filters(self, *_):
        self._filter_timer.stop()
        self._matched.clear()
        self._groups.clear()
        self._positions.clear()
        self._filters = (self.search.text().strip().casefold(), self.status_filter.currentText(),
                         self.class_filter.currentData())
        for index, item in enumerate(self._items):
            self._index_result(index, item)
        if self._selection not in self._positions:
            self._selection = None
            self._close_viewer()
        self._locate_selection()
        self._render_filtered()

    def _clear_reflow(self):
        if self._reflow is not None:
            self._reflow.stop()
            self._reflow.deleteLater()
            self._reflow = None
        if self._reflow_layer is not None:
            self._reflow_layer.hide()
            self._reflow_layer.deleteLater()
            self._reflow_layer = None

    def _render_filtered(self):
        self._clear_reflow()
        old = self._content.currentWidget()
        capture = (self._content.isVisible() and self.motion_enabled() and old is self.thumbnails
                   and bool(self._matched) and self.view.currentText() in _THUMBNAILS)
        before = old.grab() if capture else None
        self._render()
        if before is not None:
            self._reflow_layer = Snapshot(self._content, before)
            self._reflow_layer.setGeometry(old.geometry())
            self._reflow_layer.show()
            self._reflow_layer.raise_()
            self._reflow = animation(self, self._reflow_layer.tick, 140)
            self._reflow.finished.connect(self._clear_reflow)
            self._reflow.start()

    def resizeEvent(self, event):
        self._clear_reflow()
        super().resizeEvent(event)

    def _group_order(self):
        return sorted(self._groups, key=lambda group: (isinstance(group, str), group))

    def _position(self, index):
        position, group, within = self._positions[index]
        if self.view.currentText() != "分类":
            return position
        order = self._group_order()
        return within + sum(len(self._groups[key]) for key in order[:order.index(group)])

    def _ordered(self):
        if self.view.currentText() == "分类":
            return chain.from_iterable(self._groups[group] for group in self._group_order())
        return iter(self._matched)

    def _locate_selection(self):
        self._page = self._position(self._selection) // _PAGE_SIZE if self._selection is not None else 0

    def _change_page(self, offset):
        self._page += offset
        self._render()

    def _change_view(self, *_):
        self.thumbnails.zoom = 0
        self._locate_selection()
        self._render_filtered()

    def _render(self):
        matched = len(self._matched)
        total_pages = max(1, (matched + _PAGE_SIZE - 1) // _PAGE_SIZE)
        self._page = max(0, min(self._page, total_pages - 1))
        self.previous.setEnabled(self._page > 0)
        self.next.setEnabled(self._page + 1 < total_pages)
        self.count.setText(f"{matched:,} / {len(self._items):,} 张 · {self._page + 1} / {total_pages} 页")
        filtered = self._filters != ("", _STATES[0], None)
        self.clear_filters.setEnabled(filtered)
        self._update_detail()
        if not matched:
            self._empty.setText("没有符合筛选条件的图片。" if self._items else "识别图片后在此查看结果。")
            self.reset_empty.setVisible(filtered and bool(self._items))
            self._content.setCurrentWidget(self._empty_page)
            return
        start = self._page * _PAGE_SIZE
        self._page_indices = list(islice(self._ordered(), start, start + _PAGE_SIZE))
        view = self.view.currentText()
        if view in _THUMBNAILS:
            self._show_thumbnails(view)
        else:
            self._show_table(view)

    def _show_thumbnails(self, view):
        self.thumbnails.blockSignals(True)
        self.thumbnails.clear()
        self.thumbnails.set_thumbnail_size(_THUMBNAILS[view])
        for index in self._page_indices:
            item = self._items[index]
            caption = "失败" if item.error else f"{len(item.detections)} 个目标"
            if view == "分类":
                group = self._positions[index][1]
                caption = f"{self._names.get(group, group)} · {caption}"
            entry = QListWidgetItem(f"{item.path.name}\n{caption}")
            entry.setData(Qt.ItemDataRole.UserRole, index)
            entry.setToolTip(f"{item.path}\n{item.error or caption}")
            if item.thumbnail is not None:
                entry.setIcon(QIcon(pil_pixmap(item.thumbnail)))
            self.thumbnails.addItem(entry)
            if index == self._selection:
                self.thumbnails.setCurrentItem(entry)
        self.thumbnails.blockSignals(False)
        self._content.setCurrentWidget(self.thumbnails)

    def _show_table(self, view):
        self.table.setColumnHidden(3, view == "列表")
        self.table.setColumnHidden(4, view == "列表")
        selection = self.table.selectionModel()
        selection.blockSignals(True)
        self._table_model.set_rows(self._table_row(self._items[index]) for index in self._page_indices)
        if self._selection in self._page_indices:
            row_index = self._page_indices.index(self._selection)
            selection.setCurrentIndex(self._table_model.index(row_index, 0),
                                      QItemSelectionModel.SelectionFlag.ClearAndSelect | QItemSelectionModel.SelectionFlag.Rows)
        selection.blockSignals(False)
        self._content.setCurrentWidget(self.table)

    def _table_row(self, item):
        classes = ", ".join(sorted({detection.label for detection in item.detections}))
        return item.path.name, len(item.detections), self._item_status(item), f"{item.elapsed_ms:.1f} ms", classes

    def _select_thumbnail(self, item, _old):
        if item is not None:
            self._select(item.data(Qt.ItemDataRole.UserRole))

    def _select_row(self, index, _old):
        if index.isValid() and index.row() < len(self._page_indices):
            self._select(self._page_indices[index.row()])

    def _select(self, index):
        self._selection = index
        self._update_detail()

    def _update_detail(self):
        self.open_preview.setEnabled(self._selection is not None)
        if self._selection is None:
            self.detail.clear()
            return
        item = self._items[self._selection]
        message = item.error or f"{len(item.detections)} 个目标 · {item.elapsed_ms:.1f} ms"
        self.detail.setText(f"{item.path.name} · {message.splitlines()[0]}")

    def _open_viewer(self, *_):
        if self._selection is None:
            return
        revealing = self._stack.currentWidget() is not self._viewer_page and self.motion_enabled()
        item = self._items[self._selection]
        self._viewer_title.setText(item.path.name)
        self._viewer_title.setToolTip(str(item.path))
        try:
            with item.open_image() as image:
                self._viewer.show_image(pil_pixmap(image))
            self._viewer_display.setCurrentWidget(self._viewer)
        except (OSError, ValueError, RuntimeError, SyntaxError, Image.DecompressionBombError) as error:
            self._viewer.show_image(QPixmap())
            self._viewer_message.setText(str(error))
            self._viewer_display.setCurrentWidget(self._viewer_message)
        self._stack.setCurrentWidget(self._viewer_page)
        if revealing:
            self._viewer.reveal()
        self._viewer.setFocus()

    def _close_viewer(self):
        self._stack.setCurrentWidget(self._browser)
        self._viewer.show_image(QPixmap())

    def _move_selection(self, offset):
        if self._selection is None or not self._matched:
            return
        position = (self._position(self._selection) + offset) % len(self._matched)
        self._selection = next(islice(self._ordered(), position, position + 1))
        self._locate_selection()
        self._render()
        self._open_viewer()
