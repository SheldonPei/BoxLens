"""Persistent canvas appearance and annotation keyboard bindings."""

from dataclasses import dataclass
from functools import partial

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QIcon, QKeySequence, QPixmap
from PyQt6.QtWidgets import (
    QCheckBox, QColorDialog, QDoubleSpinBox, QFormLayout, QFrame, QHBoxLayout, QKeySequenceEdit,
    QLabel, QPushButton, QScrollArea, QSpinBox, QVBoxLayout, QWidget,
)

from .common import text_label


SHORTCUTS = {
    "previous": ("上一张图片", "PgUp"), "next": ("下一张图片", "PgDown"),
    "save": ("保存标注", "Ctrl+S"), "undo": ("撤销修改", "Ctrl+Z"),
    "draw": ("绘制矩形框", "R"), "delete": ("删除选中框", "Del"),
    "fit": ("适应窗口", "F"), "boxes": ("显示或隐藏标注框", "B"),
}

STYLE_KEYS = {
    "crosshair": "crosshair",
    "line_width": "line_width",
    "label_size": "label_size",
    "text_color": "label_foreground",
    "background": "label_background",
    "opacity": "label_opacity",
}


@dataclass(frozen=True)
class CanvasStyle:
    crosshair: bool = True
    line_width: float = 2.0
    label_size: int = 13
    text_color: str = "#ffffff"
    background: str = "#20252d"
    opacity: int = 85

    @classmethod
    def read(cls, settings):
        default = cls()
        if not settings:
            return default

        def value(key):
            return settings.get(STYLE_KEYS[key], getattr(default, key))

        def number(key, conversion, low, high):
            try:
                parsed = conversion(value(key))
            except (ValueError, TypeError, OverflowError):
                return getattr(default, key)
            return parsed if low <= parsed <= high else getattr(default, key)

        def color(key):
            raw = QColor(str(value(key)))
            return raw.name() if raw.isValid() else getattr(default, key)

        return cls(str(value("crosshair")).lower() in ("true", "1"),
                   number("line_width", float, .5, 8), number("label_size", int, 8, 40),
                   color("text_color"), color("background"), number("opacity", int, 0, 100))


def shortcut_key(settings, action):
    shortcuts = settings.get("shortcuts", {})
    default = SHORTCUTS[action][1]
    value = shortcuts.get(action, default) if isinstance(shortcuts, dict) else default
    return QKeySequence.fromString(str(value), QKeySequence.SequenceFormat.PortableText)


class AnnotationPreferences(QWidget):
    def __init__(self, settings, on_changed):
        super().__init__()
        self.settings, self.on_changed = settings, on_changed
        layout = QVBoxLayout(self)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        layout.addWidget(scroll)
        fields = QWidget()
        scroll.setWidget(fields)
        body = QVBoxLayout(fields)
        body.setContentsMargins(10, 8, 14, 12)
        body.addWidget(text_label("画布显示", "section"))
        style = CanvasStyle.read(settings)
        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.FieldsStayAtSizeHint)
        body.addLayout(form)
        self.crosshair = QCheckBox("显示鼠标位置的水平线和垂直线")
        self.crosshair.setChecked(style.crosshair)
        self.crosshair.toggled.connect(partial(self._write_style, "crosshair"))
        form.addRow("十字辅助线", self.crosshair)
        for key, label, widget, low, high, suffix in (
            ("line_width", "框线宽度", QDoubleSpinBox(), .5, 8, " px"),
            ("label_size", "标签字号", QSpinBox(), 8, 40, " px"),
            ("opacity", "标签背景不透明度", QSpinBox(), 0, 100, " %"),
        ):
            if isinstance(widget, QDoubleSpinBox):
                widget.setDecimals(1)
                widget.setSingleStep(.5)
            widget.setRange(low, high)
            widget.setSuffix(suffix)
            widget.setValue(getattr(style, key))
            widget.setAccessibleName(label)
            widget.valueChanged.connect(partial(self._write_style, key))
            form.addRow(label, widget)
        for key, label in (("text_color", "标签文字颜色"), ("background", "标签背景颜色")):
            button = QPushButton()
            button.setAccessibleName(label)
            self._swatch(button, getattr(style, key))
            button.clicked.connect(partial(self._pick_color, key, button, label))
            form.addRow(label, button)
        body.addSpacing(8)
        heading = QHBoxLayout()
        heading.addWidget(text_label("标注快捷键", "section"))
        heading.addStretch()
        reset = QPushButton("恢复默认快捷键")
        reset.clicked.connect(self._reset_shortcuts)
        heading.addWidget(reset)
        body.addLayout(heading)
        body.addWidget(text_label("点击输入框并按下新组合键，清除后可停用该快捷键。", "muted", wrap=True))
        shortcuts = QFormLayout()
        body.addLayout(shortcuts)
        self.shortcut_edits = {}
        for key, (label, _) in SHORTCUTS.items():
            edit = QKeySequenceEdit(shortcut_key(settings, key))
            edit.setMaximumSequenceLength(1)
            edit.setClearButtonEnabled(True)
            edit.setAccessibleName(label)
            edit.editingFinished.connect(partial(self._bind, key))
            self.shortcut_edits[key] = edit
            shortcuts.addRow(label, edit)
        self.conflict = QLabel()
        self.conflict.setWordWrap(True)
        self.conflict.hide()
        body.addWidget(self.conflict)
        body.addStretch()

    @staticmethod
    def _swatch(button, color):
        swatch = QPixmap(14, 14)
        swatch.fill(QColor(color))
        button.setIcon(QIcon(swatch))
        button.setText(color.upper())

    def _pick_color(self, key, button, label):
        color = QColorDialog.getColor(QColor(button.text()), self, label)
        if color.isValid():
            self._swatch(button, color.name())
            self._write_style(key, color.name())

    def _write_style(self, key, value):
        self.settings[STYLE_KEYS[key]] = value
        self.on_changed()

    def _bind(self, key):
        editor = self.shortcut_edits[key]
        sequence = editor.keySequence()
        occupied = {shortcut_key(self.settings, other).toString(): title
                    for other, (title, _) in SHORTCUTS.items() if other != key}
        occupied.update({QKeySequence(QKeySequence.StandardKey.Open).toString(): "打开数据集",
                         QKeySequence(Qt.Key.Key_Space).toString(): "按住空格平移"})
        if not sequence.isEmpty() and sequence.toString() in occupied:
            self.conflict.setText(f"该快捷键已用于「{occupied[sequence.toString()]}」，请选择其他按键。")
            self.conflict.show()
            editor.setKeySequence(shortcut_key(self.settings, key))
            return
        self.conflict.hide()
        shortcuts = self.settings.get("shortcuts")
        if not isinstance(shortcuts, dict):
            shortcuts = self.settings["shortcuts"] = {}
        shortcuts[key] = sequence.toString(QKeySequence.SequenceFormat.PortableText)
        self.on_changed()

    def _reset_shortcuts(self):
        self.settings.pop("shortcuts", None)
        for key, edit in self.shortcut_edits.items():
            edit.setKeySequence(shortcut_key(self.settings, key))
        self.conflict.hide()
        self.on_changed()
