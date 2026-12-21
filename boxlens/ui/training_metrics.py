"""Compact chart of per-epoch metrics from a local training result."""

import csv
from bisect import bisect_left
from math import isfinite

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QPainter, QPainterPath, QPalette, QPen
from PyQt6.QtWidgets import QComboBox, QToolTip, QWidget

from .common import column, text_label


def read_metrics(path):
    if path is None:
        return {}
    with path.open(encoding="utf-8-sig", newline="") as source:
        rows = csv.DictReader(source, skipinitialspace=True)
        keys = {name.strip(): name for name in (rows.fieldnames or ()) if name}
        if "epoch" not in keys:
            return {}
        series = {name: {} for name in keys if name != "epoch"}
        for row in rows:
            try:
                epoch = int(row[keys["epoch"]])
            except (TypeError, ValueError):
                continue
            for name, points in series.items():
                try:
                    value = float(row[keys[name]])
                except (TypeError, ValueError):
                    continue
                if isfinite(value):
                    points[epoch] = value
        return {name: sorted(points.items()) for name, points in series.items() if points}


class _SeriesChart(QWidget):
    def __init__(self):
        super().__init__()
        self.setMinimumHeight(130)
        self.setMouseTracking(True)
        self.points = []
        self.hit = None

    def set_points(self, points):
        self.points = points
        self.hit = None
        self.update()
        if points:
            self.setAccessibleName(f"{len(points)} 轮数据，最后一轮 {points[-1][1]:.4g}")
        else:
            self.setAccessibleName("暂无训练指标")

    def _plot(self):
        return QRectF(54, 14, max(8, self.width() - 66), max(8, self.height() - 40))

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        plot = self._plot()
        palette = self.palette()
        text = palette.color(QPalette.ColorRole.Text)
        muted = QColor(text)
        muted.setAlpha(50)
        painter.setPen(text)
        if not self.points:
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "完成训练后显示指标趋势")
            return
        start, end = self.points[0][0], self.points[-1][0]
        low = min(value for _, value in self.points)
        high = max(value for _, value in self.points)
        if high == low:
            delta = max(abs(high) * .1, .001)
            high, low = high + delta, low - delta

        def point(epoch, value):
            x = plot.center().x() if end == start else plot.left() + (epoch - start) / (end - start) * plot.width()
            return QPointF(x, plot.bottom() - (value - low) / (high - low) * plot.height())

        for portion in (0, .5, 1):
            y = plot.bottom() - portion * plot.height()
            painter.setPen(muted)
            painter.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
            painter.setPen(text)
            painter.drawText(QRectF(0, y - 8, 51, 16), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                             f"{low + portion * (high - low):.3g}")
        painter.drawText(QRectF(plot.left(), plot.bottom() + 4, plot.width(), 18),
                         Qt.AlignmentFlag.AlignCenter, f"轮次 {start}" if start == end else f"轮次 {start}–{end}")
        accent = palette.color(QPalette.ColorRole.Highlight)
        painter.setPen(QPen(accent, 2.1))
        painter.setBrush(accent)
        curve = QPainterPath(point(*self.points[0]))
        for entry in self.points[1:]:
            curve.lineTo(point(*entry))
        painter.drawPath(curve)
        if len(self.points) == 1 or self.hit is not None:
            painter.drawEllipse(point(*self.points[self.hit or 0]), 4, 4)

    def mouseMoveEvent(self, event):
        if not self.points:
            return
        plot = self._plot()
        fraction = max(0., min(1., (event.position().x() - plot.left()) / plot.width()))
        epoch = self.points[0][0] + (self.points[-1][0] - self.points[0][0]) * fraction
        right = min(len(self.points) - 1, bisect_left(self.points, (epoch, -float("inf"))))
        left = max(0, right - 1)
        self.hit = left if abs(self.points[left][0] - epoch) < abs(self.points[right][0] - epoch) else right
        self.update()
        index, value = self.points[self.hit]
        QToolTip.showText(event.globalPosition().toPoint(), f"第 {index} 轮 · {value:.5g}", self)

    def leaveEvent(self, event):
        self.hit = None
        self.update()
        super().leaveEvent(event)


class TrainingMetrics(QWidget):
    def __init__(self):
        super().__init__()
        self.series = {}
        layout = column(self, margins=(1, 4, 1, 0), spacing=4)
        self.selector = QComboBox()
        self.selector.setAccessibleName("选择训练指标")
        self.selector.currentTextChanged.connect(self._show_metric)
        self.selector.setEnabled(False)
        self.chart = _SeriesChart()
        self.caption = text_label("", "caption", wrap=True)
        layout.addWidget(self.selector)
        layout.addWidget(self.chart, 1)
        layout.addWidget(self.caption)

    def set_file(self, path):
        try:
            self.series = read_metrics(path)
        except (OSError, csv.Error, UnicodeError):
            self.series = {}
        self.selector.clear()
        names = sorted(self.series, key=lambda metric: ("map50" not in metric.casefold(), metric))
        self.selector.addItems(names)
        self.selector.setEnabled(bool(names))
        self._show_metric(self.selector.currentText())

    def _show_metric(self, name):
        points = self.series.get(name, [])
        self.chart.set_points(points)
        self.caption.setText(f"最新 · 第 {points[-1][0]} 轮 · {points[-1][1]:.5g}" if points else "")
