"""Windows Fluent palettes and native window treatment."""

from __future__ import annotations

import ctypes
import sys
from dataclasses import dataclass

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QFont, QIcon, QPainter, QPalette, QPen, QPixmap


@dataclass(frozen=True)
class Colors:
    base: str
    panel: str
    text: str
    muted: str
    border: str
    edge: str
    hover: str
    selected: str
    accent: str
    on_accent: str
    error: str
    success: str
    warning: str


LIGHT = Colors("#f4f2ee", "#ffffff", "#16151b", "#625d6f", "#e4dfee", "#8f829f",
               "#efebf5", "#e9e1ff", "#5743cd", "#ffffff", "#a93542", "#216b54", "#8b5314")
DARK = Colors("#0d0e15", "#181923", "#f4f0e8", "#b7b0c5", "#302e3e", "#686174",
              "#222231", "#343054", "#b7a4ff", "#1d123c", "#ff9cae", "#8bdbb1", "#ffd084")

GLYPHS = {
    "overview": "\ue80f", "annotation": "\ue70f", "quality": "\ue9d5",
    "batch": "\ue8fd", "split": "\ue8f1", "ai": "\ue946", "folder": "\ue838",
    "history": "\ue81c", "menu": "\ue700", "theme": "\ue713",
    "training": "\ue9d9", "models": "\ue8b7",
    "video": "\ue714", "recognition": "\ue722", "evaluation": "\ue9d2",
    "settings": "\ue713", "activity": "\ue9f5", "sponsor": "\ueb51", "repository": "\ue71b",
}


def icon(name: str, color: str) -> QIcon:
    pixmap = QPixmap(40, 40)
    pixmap.setDevicePixelRatio(2.0)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    font = QFont()
    font.setFamilies(["Segoe Fluent Icons", "Segoe MDL2 Assets"])
    font.setPixelSize(16)
    painter.setFont(font)
    painter.setPen(QColor(color))
    painter.drawText(0, 0, 20, 20, Qt.AlignmentFlag.AlignCenter, GLYPHS[name])
    painter.end()
    return QIcon(pixmap)


def brand() -> QIcon:
    result = QIcon()
    for size in (24, 32, 48, 64):
        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.scale(size / 32, size / 32)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#5743cd"))
        painter.drawRoundedRect(0, 0, 32, 32, 8, 8)
        painter.setPen(QPen(QColor("#ffffff"), 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        for x, y, sx, sy in ((8, 8, 1, 1), (24, 8, -1, 1), (8, 24, 1, -1), (24, 24, -1, -1)):
            painter.drawLine(x, y, x + 5 * sx, y)
            painter.drawLine(x, y, x, y + 5 * sy)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#d5c6ff"))
        painter.drawEllipse(13, 13, 6, 6)
        painter.end()
        result.addPixmap(pixmap)
    return result


def _windows_state():
    if sys.platform != "win32":
        return False, False, False
    import winreg
    from ctypes import wintypes

    class HighContrast(ctypes.Structure):
        _fields_ = [("size", wintypes.UINT), ("flags", wintypes.DWORD), ("scheme", wintypes.LPWSTR)]

    contrast = HighContrast()
    contrast.size = ctypes.sizeof(contrast)
    ctypes.windll.user32.SystemParametersInfoW(0x0042, contrast.size, ctypes.byref(contrast), 0)
    dark, transparency = False, True
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as key:
            dark = winreg.QueryValueEx(key, "AppsUseLightTheme")[0] == 0
            transparency = winreg.QueryValueEx(key, "EnableTransparency")[0] != 0
    except OSError:
        pass
    return dark, bool(contrast.flags & 1), transparency and sys.getwindowsversion().build >= 22000


def _contrast_colors():
    def hex_color(index):
        value = ctypes.windll.user32.GetSysColor(index)
        return QColor(value & 255, value >> 8 & 255, value >> 16 & 255).name()

    background, text = hex_color(5), hex_color(8)
    accent, on_accent = hex_color(13), hex_color(14)
    return Colors(background, background, text, text, text, text, background,
                  accent, accent, on_accent, text, text, text)


class Theme:
    def __init__(self, window, native_effects=True):
        self.window = window
        self.native_effects = native_effects
        self.previous = None
        self.colors = LIGHT
        self.high_contrast = False

    def update(self, preference="system", *, force=False):
        system_dark, contrast, transparent = _windows_state()
        dark = system_dark if preference == "system" else preference == "dark"
        state = (dark, contrast, transparent)
        if state == self.previous and not force:
            return False
        self.previous = state
        self.high_contrast = contrast
        self.colors = _contrast_colors() if contrast else DARK if dark else LIGHT
        palette = QPalette()
        c = self.colors
        entries = {
            "Window": c.base, "Base": c.panel, "AlternateBase": c.hover, "Text": c.text,
            "WindowText": c.text, "Button": c.panel, "ButtonText": c.text, "PlaceholderText": c.muted,
            "Highlight": c.accent, "HighlightedText": c.on_accent, "ToolTipBase": c.panel, "ToolTipText": c.text,
        }
        for key, value in entries.items():
            palette.setColor(getattr(QPalette.ColorRole, key), QColor(value))
        palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, QColor(c.muted))
        self.window.setPalette(palette)
        self.window.setStyleSheet(stylesheet(c, contrast))
        if self.native_effects and self.window.isVisible() and sys.platform == "win32":
            self._backdrop(dark, contrast, transparent and not contrast)
        return True

    def _backdrop(self, dark, contrast, mica):
        try:
            import pywinstyles

            handle = ctypes.c_void_p(int(self.window.winId()))
            if contrast:
                pywinstyles.apply_style(self.window, "normal")
            else:
                if mica:
                    pywinstyles.apply_style(self.window, "mica")
                pywinstyles.apply_style(self.window, "dark" if dark else "light")
            # Newer Windows 11 builds expose the documented system backdrop attribute.
            type_value = ctypes.c_int(2 if mica else 1)
            style_result = ctypes.windll.dwmapi.DwmSetWindowAttribute(
                handle, 38, ctypes.byref(type_value), ctypes.sizeof(type_value)
            )
            if mica and style_result != 0:
                mica = False
            if not mica:
                ctypes.windll.dwmapi.DwmSetWindowAttribute(handle, 38, ctypes.byref(type_value := ctypes.c_int(1)), 4)
        except (ImportError, AttributeError, OSError, RuntimeError, ValueError):
            pass


def stylesheet(c: Colors, contrast: bool) -> str:
    select_text = c.on_accent if contrast else c.text
    primary = c.accent if contrast else (
        f"qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 {c.accent}, "
        f"stop:1 {QColor(c.accent).lighter(109).name()})"
    )
    return f"""
    QMainWindow, QDialog, #shell, #rail {{ background: {c.base}; color: {c.text}; }}
    #rail {{ background: {c.panel}; border-right: 1px solid {c.border}; }}
    #topbar {{ background: {c.panel}; border-bottom: 1px solid {c.border}; }}
    #footer {{ background: {c.panel}; border-top: 1px solid {c.border}; }}
    QFrame#sponsorPanel, QFrame#commandPalette, QFrame#workspaceGuide {{
        background: {c.panel}; border: 1px solid {c.edge}; border-radius: 12px;
    }}
    QFrame#guideHighlight {{ background: transparent; border: 2px solid {c.accent}; border-radius: 8px; }}
    QWidget#railIndicator, QWidget#tabIndicator {{ background: {c.accent}; border-radius: 1px; }}
    QFrame#toastStack {{ background: transparent; border: 0; }}
    QFrame[role="toast"] {{
        background: {c.panel}; border: 1px solid {c.border}; border-left: 3px solid {c.accent}; border-radius: 9px;
    }}
    QFrame[role="toast"][status="success"] {{ border-left-color: {c.success}; }}
    QFrame[role="toast"][status="error"] {{ border-left-color: {c.error}; }}
    QFrame[role="toast"][status="partial"] {{ border-left-color: {c.warning}; }}
    QWidget {{ color: {c.text}; font-size: 14px; }}
    QLabel {{ background: transparent; }}
    QLabel[role="brand"] {{ font-weight: 650; font-size: 15px; }}
    QLabel[role="title"] {{ font-weight: 650; font-size: 28px; }}
    QLabel[role="section"] {{ font-weight: 600; font-size: 18px; }}
    QLabel[role="stat"] {{ font-weight: 650; font-size: 28px; }}
    QLabel[role="toastTitle"] {{ font-weight: 650; font-size: 13px; }}
    QLabel[role="badge"] {{
        border: 1px solid {c.border}; background: {c.hover}; color: {c.muted};
        border-radius: 8px; padding: 2px 7px; font-size: 12px;
    }}
    QLabel[role="muted"], QLabel[role="caption"] {{ color: {c.muted}; }}
    QLabel[role="caption"] {{ font-size: 12px; }}
    QLabel[role="error"] {{ color: {c.error}; }}
    QLabel[role="success"] {{ color: {c.success}; }}
    QLabel[role="warning"] {{ color: {c.warning}; }}
    QFrame[role="card"] {{ background: {c.panel}; border: 1px solid {c.border}; border-radius: 10px; }}
    QFrame[role="drop"] {{
        background: {c.panel}; border: 1px dashed {c.edge}; border-radius: 10px;
    }}
    QFrame[role="drop"][dragOver="true"] {{ background: {c.selected}; border-color: {c.accent}; }}
    QFrame[role="separator"] {{ background: {c.border}; }}
    QPushButton, QToolButton {{
        background: {c.hover}; border: 1px solid transparent;
        border-radius: 6px; padding: 5px 12px; min-height: 22px;
    }}
    QPushButton:hover, QToolButton:hover {{ background: {c.selected}; }}
    QPushButton:pressed, QToolButton:pressed, QPushButton:checked {{ background: {c.selected}; color: {select_text}; }}
    QPushButton:disabled, QToolButton:disabled {{ color: {c.muted}; background: transparent; }}
    QPushButton:focus, QToolButton:focus, QLineEdit:focus, QComboBox:focus,
    QSpinBox:focus, QDoubleSpinBox:focus, QPlainTextEdit:focus {{ border: 1px solid {c.accent}; }}
    QPushButton[role="primary"] {{
        background: {primary}; color: {c.on_accent}; border: 1px solid {c.accent}; font-weight: 600;
    }}
    QPushButton[role="primary"]:hover {{ border-color: {c.text}; }}
    QPushButton[role="primary"]:focus {{ border: 2px solid {c.text}; padding: 4px 11px; }}
    QPushButton[role="primary"]:disabled {{ background: {c.hover}; color: {c.muted}; border-color: {c.border}; }}
    QPushButton[role="danger"] {{ color: {c.error}; background: transparent; }}
    QPushButton[role="danger"]:hover {{ background: {c.selected}; }}
    QPushButton[role="nav"] {{
        text-align: left; padding: 6px 10px 6px 14px; min-height: 23px;
        border: 1px solid transparent; border-radius: 4px; background: transparent;
    }}
    QPushButton[role="nav"]:hover {{ background: {c.hover}; }}
    QPushButton[role="nav"]:checked {{ background: {c.selected}; color: {select_text}; font-weight: 600; }}
    QPushButton[role="nav"]:focus {{ border-color: {c.accent}; }}
    QPushButton[role="nav"][compact="true"] {{ text-align: center; padding-left: 5px; padding-right: 5px; }}
    QPushButton[role="key"] {{
        background: {c.hover}; color: {c.muted}; font-size: 12px; padding-left: 7px; padding-right: 7px;
        border: 1px solid {c.border};
    }}
    QPushButton[role="key"]:hover {{ color: {c.text}; border-color: {c.edge}; }}
    QPushButton[role="chip"] {{ min-height: 17px; padding: 2px 10px; border-radius: 10px; }}
    QPushButton[role="chip"]:checked {{ background: {c.selected}; border-color: {c.accent}; }}
    QPushButton[role="flat"], QToolButton[role="flat"] {{ background: transparent; border-color: transparent; }}
    QPushButton[role="flat"]:hover, QToolButton[role="flat"]:hover {{ background: {c.hover}; }}
    QPushButton[role="flat"]:focus, QToolButton[role="flat"]:focus {{ border-color: {c.accent}; }}
    QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QPlainTextEdit {{
        background: {c.panel}; border: 1px solid {c.border}; border-radius: 6px;
        padding: 5px 8px; min-height: 21px; selection-background-color: {c.accent}; selection-color: {c.on_accent};
    }}
    QComboBox {{ padding-right: 20px; }}
    QComboBox::drop-down {{ width: 18px; border: 0; }}
    QComboBox QAbstractItemView, QMenu {{
        background: {c.panel}; border: 1px solid {c.edge};
        selection-background-color: {c.selected}; selection-color: {select_text};
    }}
    QMenu::item {{ padding: 6px 22px 6px 12px; }}
    QMenu::item:selected {{ background: {c.selected}; color: {select_text}; }}
    QTableView, QListView {{
        background: {c.panel}; alternate-background-color: {c.base}; gridline-color: {c.border};
        border: 1px solid transparent; border-radius: 6px;
        selection-background-color: {c.selected}; selection-color: {select_text};
    }}
    #commandPalette QListView::item {{ min-height: 29px; padding: 2px 8px; }}
    QTableView:focus, QListView:focus {{ border-color: {c.accent}; }}
    QHeaderView {{ background: {c.panel}; }}
    QHeaderView::section {{
        background: {c.panel}; color: {c.muted}; border: 0; border-bottom: 1px solid {c.border};
        padding: 5px 8px; font-weight: 600;
    }}
    QSplitter::handle {{ background: transparent; }}
    QSplitter::handle:hover {{ background: {c.selected}; }}
    QDockWidget {{ color: {c.text}; }}
    QDockWidget::title {{ background: {c.hover}; padding: 6px 8px; }}
    QDockWidget::close-button, QDockWidget::float-button {{ border: 0; background: transparent; }}
    QDockWidget::close-button:hover, QDockWidget::float-button:hover {{ background: {c.selected}; }}
    QTabWidget::pane {{ border: 0; }}
    QTabBar::tab {{ background: {c.base}; color: {c.muted}; padding: 9px 14px; border-bottom: 2px solid transparent; }}
    QTabBar::tab:hover {{ background: {c.hover}; }}
    QTabBar::tab:selected {{ color: {c.text}; border-bottom-color: {c.accent}; font-weight: 600; }}
    QTabBar[motionTabs="true"]::tab:selected {{ border-bottom-color: transparent; }}
    QCheckBox {{ spacing: 7px; padding: 3px; }}
    QCheckBox:focus {{ border: 1px solid {c.accent}; border-radius: 4px; padding: 2px; }}
    QProgressBar {{ background: {c.border}; border: 0; border-radius: 4px; min-height: 8px; max-height: 8px; }}
    QProgressBar::chunk {{ background: {c.accent}; border-radius: 4px; }}
    QToolTip {{ color: {c.text}; background: {c.panel}; border: 1px solid {c.edge}; padding: 4px; }}
    QScrollBar:vertical {{ background: {c.base}; width: 10px; }}
    QScrollBar:horizontal {{ background: {c.base}; height: 10px; }}
    QScrollBar::handle {{ background: {c.edge}; border: 2px solid {c.base}; border-radius: 4px; min-height: 24px; min-width: 24px; }}
    QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
    QScrollBar::add-page, QScrollBar::sub-page {{ background: none; }}
    """
