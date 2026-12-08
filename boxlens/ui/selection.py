"""Persistent file selection across searches and filtered views."""

from PySide6.QtCore import QModelIndex, Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QAbstractItemView, QDialog, QLineEdit

from .common import LABEL_NAMES, SPLIT_NAMES, Rows, button, column, row, table, text_label


class FileRows(Rows):
    def __init__(self, samples, selected, on_change, parent):
        super().__init__(("图片文件", "划分", "标签状态", "框数"), parent)
        self.samples = tuple(samples)
        self.keys = {sample.key for sample in self.samples}
        self.checked = self.keys.intersection(selected)
        self.on_change = on_change
        self.visible = ()

    def filter(self, query):
        needle = query.strip().casefold()
        self.beginResetModel()
        self.visible = tuple(sample for sample in self.samples if needle in sample.key.casefold())
        self.rows = [
            (sample.key, SPLIT_NAMES.get(sample.split, sample.split),
             "已确认负样本" if sample.negative else LABEL_NAMES[sample.label_state], len(sample.boxes))
            for sample in self.visible
        ]
        self.endResetModel()
        self.on_change()

    def flags(self, index):
        flags = super().flags(index)
        return flags | Qt.ItemFlag.ItemIsUserCheckable if index.isValid() and index.column() == 0 else flags

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if index.isValid() and index.column() == 0 and role == Qt.ItemDataRole.CheckStateRole:
            return Qt.CheckState.Checked if self.visible[index.row()].key in self.checked else Qt.CheckState.Unchecked
        return super().data(index, role)

    def setData(self, index, value, role=Qt.ItemDataRole.EditRole):
        if role != Qt.ItemDataRole.CheckStateRole or not index.isValid() or index.column() != 0:
            return False
        check = value == Qt.CheckState.Checked or value == Qt.CheckState.Checked.value
        self.set_checked([self.visible[index.row()].key], check)
        return True

    def set_checked(self, keys, check):
        if check:
            self.checked.update(keys)
        else:
            self.checked.difference_update(keys)
        if self.visible:
            self.dataChanged.emit(self.index(0, 0), self.index(len(self.visible) - 1, 0),
                                  [Qt.ItemDataRole.CheckStateRole])
        self.on_change()


class FileSelectionDialog(QDialog):
    def __init__(self, parent, samples, selected=()):
        super().__init__(parent)
        self.setWindowTitle("选择图片文件")
        self.resize(775, 565)
        layout = column(self, margins=(20, 18, 20, 16), spacing=12)
        layout.addWidget(text_label("选择图片文件", "section"))
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索相对路径")
        self.search.setClearButtonEnabled(True)
        self.search.setAccessibleName("搜索图片文件")
        layout.addWidget(self.search)
        controls = row()
        self.select_visible = button("全选可见", self._select_visible)
        self.select_all = button("全选整个范围", lambda: self.model.set_checked(self.model.keys, True))
        self.clear_all = button("清空选择", lambda: self.model.set_checked(self.model.keys, False))
        controls.addWidget(self.select_visible)
        controls.addWidget(self.select_all)
        controls.addWidget(self.clear_all)
        controls.addStretch()
        layout.addLayout(controls)
        self.view, _ = table(("图片文件", "划分", "标签状态", "框数"))
        self.model = FileRows(samples, selected, self._update_count, self.view)
        self.view.setModel(self.model)
        self.view.horizontalHeader().setStretchLastSection(False)
        self.view.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.view.setAccessibleName("可多选的图片文件")
        self.view.setColumnWidth(1, 100)
        self.view.setColumnWidth(2, 130)
        self.view.setColumnWidth(3, 62)
        layout.addWidget(self.view, 1)
        selection = row()
        selection.addWidget(button("勾选高亮行", lambda: self._mark_highlighted(True)))
        selection.addWidget(button("取消勾选高亮行", lambda: self._mark_highlighted(False)))
        selection.addStretch()
        selection.addWidget(text_label("Ctrl 点选 · Shift 连选 · 空格勾选高亮行", "caption"))
        layout.addLayout(selection)
        footer = row()
        self.count = text_label("", "muted")
        self.apply_button = button("应用选择", self.accept, "primary")
        footer.addWidget(self.count, 1)
        footer.addWidget(button("取消", self.reject))
        footer.addWidget(self.apply_button)
        layout.addLayout(footer)
        self.search.textChanged.connect(self.model.filter)
        self.space = QShortcut(QKeySequence("Space"), self.view)
        self.space.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.space.activated.connect(self._toggle_highlighted)
        self.all_visible = QShortcut(QKeySequence.StandardKey.SelectAll, self.view)
        self.all_visible.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.all_visible.activated.connect(self._select_visible)
        self.model.filter("")

    def _select_visible(self):
        self.model.set_checked((sample.key for sample in self.model.visible), True)

    def _highlighted_keys(self):
        return [self.model.visible[index.row()].key for index in self.view.selectionModel().selectedRows()]

    def _mark_highlighted(self, checked):
        self.model.set_checked(self._highlighted_keys(), checked)

    def _toggle_highlighted(self):
        keys = self._highlighted_keys()
        self.model.set_checked(keys, any(key not in self.model.checked for key in keys))

    def _update_count(self):
        self.count.setText(f"已选 {len(self.model.checked):,} / {len(self.model.samples):,} 张 · 当前显示 {len(self.model.visible):,} 张")

    def selected_keys(self):
        return tuple(sample.key for sample in self.model.samples if sample.key in self.model.checked)
