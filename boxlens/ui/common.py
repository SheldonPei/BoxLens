"""Shared page, table and background job widgets."""

from __future__ import annotations

import threading
import time

from PyQt6.QtCore import QAbstractTableModel, QModelIndex, QObject, Qt, QThread, pyqtSignal, pyqtSlot
from PyQt6.QtWidgets import (
    QAbstractItemView, QCheckBox, QFrame, QHBoxLayout, QHeaderView, QLabel, QMenu, QPushButton,
    QTableView, QVBoxLayout, QWidget,
)

from ..data import Cancelled


ISSUE_NAMES = {
    "missing_label": "标签缺失", "empty_label": "空标签", "invalid_row": "标注行格式异常",
    "invalid_class": "类别无效", "invalid_coordinates": "坐标无效", "duplicate_box": "重复框",
    "orphan_label": "孤立标签", "broken_image": "图片无法读取", "duplicate_image": "重复图片",
    "pair_collision": "图像或标签路径冲突", "invalid_encoding": "标签编码异常",
    "label_read_error": "标签无法读取", "read_only_label": "标签只读", "split_conflict": "图片划分冲突",
}
SPLIT_NAMES = {"": "未划分", "train": "训练集", "val": "验证集", "test": "测试集"}
LABEL_NAMES = {"valid": "有标注", "missing": "标签缺失", "empty": "空标签", "invalid": "标签异常"}


def text_label(text="", role="", *, wrap=False):
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    if role:
        label.setProperty("role", role)
    label.setWordWrap(wrap)
    return label


def button(text, callback=None, role=""):
    element = QPushButton(text)
    if role:
        element.setProperty("role", role)
    if callback is not None:
        element.clicked.connect(callback)
    return element


def column(parent=None, *, margins=(0, 0, 0, 0), spacing=8):
    layout = QVBoxLayout(parent)
    layout.setContentsMargins(*margins)
    layout.setSpacing(spacing)
    return layout


def row(parent=None, *, margins=(0, 0, 0, 0), spacing=8):
    layout = QHBoxLayout(parent)
    layout.setContentsMargins(*margins)
    layout.setSpacing(spacing)
    return layout


def card():
    frame = QFrame()
    frame.setProperty("role", "card")
    return frame


class Page(QWidget):
    def __init__(self, title, description=""):
        super().__init__()
        self.body = column(self, margins=(24, 18, 24, 20), spacing=12)
        header = row()
        self.title = text_label(title, "title")
        header.addWidget(self.title)
        header.addStretch()
        self.header = header
        self.body.addLayout(header)
        if description:
            self.body.addWidget(text_label(description, "muted", wrap=True))


class Rows(QAbstractTableModel):
    def __init__(self, headers, parent=None):
        super().__init__(parent)
        self.headers = tuple(headers)
        self.rows = []

    def set_rows(self, values):
        self.beginResetModel()
        self.rows = list(values)
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.headers)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return self.headers[section]
        return None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or role not in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole):
            return None
        value = self.rows[index.row()][index.column()]
        return "" if value is None else str(value)


def table(headers, stretch=0):
    view = QTableView()
    model = Rows(headers, view)
    view.setModel(model)
    view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    view.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    view.setAlternatingRowColors(True)
    view.setShowGrid(False)
    view.setWordWrap(False)
    view.verticalHeader().hide()
    view.verticalHeader().setDefaultSectionSize(32)
    header = view.horizontalHeader()
    header.setDefaultSectionSize(104)
    header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
    header.setSectionsMovable(True)
    header.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
    header.customContextMenuRequested.connect(lambda point: _table_columns(view, model.headers, point))
    if stretch is not None:
        header.setSectionResizeMode(stretch, QHeaderView.ResizeMode.Stretch)
    return view, model


def _table_columns(view, names, point):
    header = view.horizontalHeader()
    menu = QMenu(view)
    visible = sum(not view.isColumnHidden(index) for index in range(len(names)))
    for index, name in enumerate(names):
        action = menu.addAction(name)
        action.setCheckable(True)
        action.setChecked(not view.isColumnHidden(index))
        action.setEnabled(visible > 1 or view.isColumnHidden(index))
        action.toggled.connect(lambda checked, column=index: view.setColumnHidden(column, not checked))
    menu.addSeparator()

    def reset():
        for index in range(len(names)):
            view.setColumnHidden(index, False)
            header.moveSection(header.visualIndex(index), index)

    menu.addAction("恢复默认列顺序", reset)
    menu.exec(header.mapToGlobal(point))
    menu.deleteLater()


class Job(QThread):
    updated = pyqtSignal(object, object, str)

    def __init__(self, work, parent):
        super().__init__(parent)
        self.work = work
        self.stop = threading.Event()
        self.last_update = 0.0
        self.value = None
        self.fault = None

    def progress(self, done, total, message):
        now = time.monotonic()
        if done == total or now - self.last_update >= 0.04:
            self.updated.emit(done, total, str(message))
            self.last_update = now

    def run(self):
        try:
            self.value = self.work(self.progress, self.stop.is_set)
        except Exception as fault:
            self.fault = fault


class Jobs(QObject):
    progress = pyqtSignal(object, object, str)
    busy_changed = pyqtSignal(bool)
    error = pyqtSignal(str)
    cancelled = pyqtSignal()
    settled = pyqtSignal(str, object)

    def __init__(self, parent):
        super().__init__(parent)
        self.thread = None
        self.callback = None

    @property
    def busy(self):
        return self.thread is not None

    def start(self, work, callback):
        if self.busy:
            return False
        self.thread = Job(work, self)
        self.callback = callback
        self.thread.updated.connect(self.progress, Qt.ConnectionType.QueuedConnection)
        self.thread.finished.connect(self._finish)
        self.busy_changed.emit(True)
        self.thread.start()
        return True

    def cancel(self):
        if self.thread is not None:
            self.thread.stop.set()

    @pyqtSlot()
    def _finish(self):
        thread = self.thread
        thread.wait()
        value, fault = thread.value, thread.fault
        self.thread = None
        thread.deleteLater()
        callback, self.callback = self.callback, None
        self.busy_changed.emit(False)
        if isinstance(fault, Cancelled):
            self.settled.emit("cancelled", str(fault))
            self.cancelled.emit()
        elif fault is not None:
            self.settled.emit("error", str(fault) or type(fault).__name__)
            self.error.emit(str(fault) or type(fault).__name__)
        else:
            self.settled.emit("success", value)
            try:
                callback(value)
            except (OSError, ValueError) as exc:
                self.error.emit(str(exc))


def checkbox(text, checked=False):
    value = QCheckBox(text)
    value.setChecked(checked)
    return value
