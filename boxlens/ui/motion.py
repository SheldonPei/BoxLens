"""Short, interruptible animations for Qt navigation and in-place overlays."""

from __future__ import annotations

import ctypes
import sys

from PyQt6.QtCore import QEasingCurve, QPoint, QPointF, QRect, QVariantAnimation, Qt
from PyQt6.QtGui import QColor, QPainter, QPainterPath, QRegion
from PyQt6.QtWidgets import QProgressBar, QStackedWidget, QTabWidget, QWidget


def system_motion_enabled():
    if sys.platform != "win32":
        return True
    enabled = ctypes.c_int(1)
    success = ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(enabled), 0)
    return not success or bool(enabled.value)


def animation(owner, callback, duration=180):
    effect = QVariantAnimation(owner)
    effect.setStartValue(0.0)
    effect.setEndValue(1.0)
    effect.setDuration(duration)
    effect.setEasingCurve(QEasingCurve.Type.OutCubic)
    effect.valueChanged.connect(callback)
    return effect


class Snapshot(QWidget):
    def __init__(self, parent, image, *, origin=None):
        super().__init__(parent)
        self.image = image
        self.origin = origin
        self.amount = 0.0
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    def tick(self, amount):
        self.amount = amount
        self.update()

    def paintEvent(self, _event):
        painter = QPainter(self)
        if self.origin is None:
            painter.setOpacity(1.0 - self.amount)
            painter.drawPixmap(QPoint(round(-14 * self.amount), 0), self.image)
        else:
            size = max(self.origin.x(), self.width() - self.origin.x())
            height = max(self.origin.y(), self.height() - self.origin.y())
            radius = (size**2 + height**2)**.5 * self.amount
            clip = QPainterPath()
            clip.addRect(0, 0, self.width(), self.height())
            reveal = QPainterPath()
            reveal.addEllipse(QPointF(self.origin), radius, radius)
            painter.setClipPath(clip.subtracted(reveal))
            painter.drawPixmap(QPoint(), self.image)


class AnimatedStack(QStackedWidget):
    """Raise both pages in one window while a snapshot of the previous page fades out."""

    def __init__(self, parent=None, *, motion_enabled=lambda: True):
        super().__init__(parent)
        self.motion_enabled = motion_enabled
        self.transition = None
        self.layer = None

    def _clear(self):
        if self.transition is not None:
            self.transition.stop()
            self.transition.deleteLater()
            self.transition = None
        if self.layer is not None:
            self.layer.hide()
            self.layer.deleteLater()
            self.layer = None

    def setCurrentIndex(self, index):
        old = self.currentWidget()
        if old is None or self.currentIndex() == index or not 0 <= index < self.count():
            super().setCurrentIndex(index)
            return
        self._clear()
        paint = self.isVisible() and old.isVisible() and self.motion_enabled()
        picture = old.grab() if paint else None
        rect = old.geometry()
        super().setCurrentIndex(index)
        if picture is not None:
            self.layer = Snapshot(self, picture)
            self.layer.setGeometry(rect)
            self.layer.show()
            self.layer.raise_()
            self.transition = animation(self, self.layer.tick)
            self.transition.finished.connect(self._clear)
            self.transition.start()

    def setCurrentWidget(self, widget):
        self.setCurrentIndex(self.indexOf(widget))

    def resizeEvent(self, event):
        self._clear()
        super().resizeEvent(event)


class MotionTabs(QTabWidget):
    """Animate the active indicator after the native tab switch."""

    def __init__(self, parent=None, *, motion_enabled=lambda: True):
        super().__init__(parent)
        self.motion_enabled = motion_enabled
        self.tabBar().setProperty("motionTabs", True)
        self.indicator = QWidget(self.tabBar())
        self.indicator.setObjectName("tabIndicator")
        self.indicator.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.indicator.hide()
        self.effect = None
        self.tabBar().installEventFilter(self)
        self.currentChanged.connect(self._update_indicator)

    def _update_indicator(self, *_args, animated=True):
        if self.effect is not None:
            self.effect.stop()
            self.effect.deleteLater()
            self.effect = None
        tab = self.tabBar().tabRect(self.currentIndex())
        if not tab.isValid():
            self.indicator.hide()
            return
        end = QRect(tab.x() + 9, tab.bottom() - 2, max(1, tab.width() - 18), 3)
        start = self.indicator.geometry()
        if animated and self.indicator.isVisible() and self.motion_enabled() and start != end:
            def tick(amount):
                x = round(start.x() + (end.x() - start.x()) * amount)
                width = round(start.width() + (end.width() - start.width()) * amount)
                self.indicator.setGeometry(x, end.y(), width, end.height())

            self.effect = animation(self, tick, 170)
            self.effect.start()
        else:
            self.indicator.setGeometry(end)
        self.indicator.show()
        self.indicator.raise_()

    def eventFilter(self, widget, event):
        from PyQt6.QtCore import QEvent

        if widget is self.tabBar() and event.type() in (QEvent.Type.Resize, QEvent.Type.Show):
            self._update_indicator(animated=False)
        return super().eventFilter(widget, event)


class SmoothProgress(QProgressBar):
    """Ease changes to determinate progress without delaying task state transitions."""

    def __init__(self, parent=None, *, motion_enabled=lambda: True):
        super().__init__(parent)
        self.motion_enabled = motion_enabled
        self.effect = animation(self, self._tick, 130)
        self.target = self.value()
        self.origin = self.target

    def _tick(self, amount):
        value = round(self.origin + (self.target - self.origin) * amount)
        super().setValue(value)

    def setRange(self, minimum, maximum):
        if (minimum, maximum) != (self.minimum(), self.maximum()):
            self.effect.stop()
            super().setRange(minimum, maximum)
            self.target = self.value()

    def setValue(self, value):
        if value == self.target and self.effect.state() == QVariantAnimation.State.Running:
            return
        self.effect.stop()
        self.target = value
        self.origin = self.value()
        if self.isVisible() and self.maximum() > self.minimum() and self.origin >= self.minimum() and (
            value > self.origin and value - self.origin < (self.maximum() - self.minimum()) * .7
        ) and self.motion_enabled():
            self.effect.start()
        else:
            super().setValue(value)
