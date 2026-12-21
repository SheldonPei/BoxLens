"""Zoomable original-image canvas and interactive normalized rectangles."""

from __future__ import annotations

from PyQt6.QtCore import QEvent, QPointF, QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QFontMetricsF, QImageReader, QPainter, QPalette, QPen, QPixmap, QPolygonF
from PyQt6.QtWidgets import QFrame, QGraphicsScene, QGraphicsView, QWidget

from ..data import Box
from .annotation_preferences import CanvasStyle


BOX_COLORS = ("#60cdff", "#7be477", "#ffe06b", "#ffa6d6", "#ffb583", "#bdb1ff", "#52e4cb")


class CanvasMinimap(QWidget):
    def __init__(self, canvas):
        super().__init__(canvas.viewport())
        self.canvas = canvas
        self.image = QPixmap()
        self.setFixedSize(126, 90)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setAccessibleName("画布缩略导航")
        self.setToolTip("拖动缩略图定位画布")
        self.hide()
        for bar in (canvas.horizontalScrollBar(), canvas.verticalScrollBar()):
            bar.rangeChanged.connect(self.sync)
            bar.valueChanged.connect(self.update)

    def set_image(self, pixmap):
        self.image = pixmap.scaled(QSize(114, 78), Qt.AspectRatioMode.KeepAspectRatio,
                                   Qt.TransformationMode.SmoothTransformation) if pixmap is not None else QPixmap()
        self.sync()

    def sync(self, *_):
        view = self.canvas.viewport()
        visible = (not self.image.isNull() and not self.canvas.fit_active and self.canvas.draw_class is None and
                   view.width() >= 2 * self.width() and view.height() >= 2 * self.height() and
                   any(bar.maximum() > bar.minimum()
                       for bar in (self.canvas.horizontalScrollBar(), self.canvas.verticalScrollBar())))
        if visible:
            self.move(view.width() - self.width() - 10, view.height() - self.height() - 10)
            self.raise_()
            self.update()
        self.setVisible(visible)

    def _image_area(self):
        width, height = self.image.width(), self.image.height()
        return QRectF((self.width() - width) / 2, (self.height() - height) / 2, width, height)

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        palette = self.palette()
        surface = QRectF(self.rect()).adjusted(.5, .5, -.5, -.5)
        painter.setPen(palette.color(QPalette.ColorRole.Mid))
        painter.setBrush(palette.color(QPalette.ColorRole.Base))
        painter.drawRoundedRect(surface, 6, 6)
        area = self._image_area()
        painter.drawPixmap(area, self.image, QRectF(self.image.rect()))
        scene = self.canvas.image_rect
        visible = self.canvas.mapToScene(self.canvas.viewport().rect()).boundingRect().intersected(scene)
        if not visible.isEmpty():
            scale_x, scale_y = area.width() / scene.width(), area.height() / scene.height()
            frame = QRectF(area.left() + visible.left() * scale_x, area.top() + visible.top() * scale_y,
                           visible.width() * scale_x, visible.height() * scale_y)
            painter.setPen(QPen(palette.color(QPalette.ColorRole.HighlightedText), 3))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(frame)
            painter.setPen(QPen(palette.color(QPalette.ColorRole.Highlight), 1.5))
            painter.drawRect(frame)

    def _navigate(self, event):
        area, image = self._image_area(), self.canvas.image_rect
        if area.isEmpty():
            return
        position = event.position() - area.topLeft()
        x = max(0, min(1, position.x() / area.width()))
        y = max(0, min(1, position.y() / area.height()))
        self.canvas.centerOn(QPointF(x * image.width(), y * image.height()))
        self.update()
        event.accept()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            self._navigate(event)

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.MouseButton.LeftButton:
            self._navigate(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            event.accept()


class Canvas(QGraphicsView):
    selection_changed = pyqtSignal(int)
    boxes_changed = pyqtSignal(object)

    def __init__(self, *, read_only=False, minimap=False):
        super().__init__()
        self.setScene(QGraphicsScene(self))
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName("标注画布")
        self.read_only = read_only
        self.image_rect = QRectF()
        self.boxes = ()
        self.candidates = ()
        self.classes = ()
        self.candidate_classes = ()
        self.hidden = False
        self.selected = -1
        self.draw_class = None
        self.fit_active = True
        self.space = False
        self.drag = None
        self.preview = None
        self.appearance = CanvasStyle()
        self.pointer = None
        self.minimap = CanvasMinimap(self) if minimap else None
        self.set_empty_message("运行模型后，选择图片查看预测框。" if read_only else "打开数据集后可查看和绘制标注。")

    def set_empty_message(self, message):
        self.empty_message = message
        self.setAccessibleDescription(message)
        self.viewport().update()

    def apply_settings(self, settings):
        self.appearance = CanvasStyle.read(settings)
        self.viewport().update()

    @property
    def has_image(self):
        return not self.image_rect.isEmpty()

    def set_image(self, path, classes=()):
        self.scene().clear()
        self.image_rect = QRectF()
        self.classes = tuple(classes)
        self.boxes, self.candidates, self.selected = (), (), -1
        self.drag, self.preview = None, None
        self.pointer = None
        pixmap = None
        if path is not None:
            reader = QImageReader(str(path))
            reader.setAutoTransform(True)
            image = reader.read()
            if not image.isNull():
                pixmap = QPixmap.fromImage(image)
                self.scene().addPixmap(pixmap)
                self.image_rect = QRectF(0, 0, image.width(), image.height())
        self.scene().setSceneRect(self.image_rect if self.has_image else QRectF(0, 0, 1, 1))
        self.fit()
        if self.minimap is not None:
            self.minimap.set_image(pixmap)

    def set_boxes(self, boxes):
        self.boxes = tuple(boxes)
        if self.selected >= len(self.boxes):
            self.selected = -1
        self.viewport().update()

    def set_candidates(self, boxes, classes):
        self.candidates = tuple(boxes)
        self.candidate_classes = tuple(classes)
        self.viewport().update()

    def select(self, index):
        if self.selected != index:
            self.selected = index
            self.selection_changed.emit(index)
            self.viewport().update()

    def set_draw_class(self, class_id):
        self.draw_class = class_id
        self.viewport().setCursor(Qt.CursorShape.CrossCursor if class_id is not None else Qt.CursorShape.ArrowCursor)
        if self.minimap is not None:
            self.minimap.sync()

    def set_boxes_visible(self, visible):
        self.hidden = not visible
        self.viewport().update()

    def fit(self):
        self.fit_active = True
        if self.has_image:
            self.resetTransform()
            self.fitInView(self.image_rect, Qt.AspectRatioMode.KeepAspectRatio)
        else:
            self.resetTransform()
        self.viewport().update()
        if self.minimap is not None:
            self.minimap.sync()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.fit_active and self.has_image:
            self.fit()
        elif self.minimap is not None:
            self.minimap.sync()

    def wheelEvent(self, event):
        if not self.has_image or not event.angleDelta().y():
            super().wheelEvent(event)
            return
        factor = 1.18 ** (event.angleDelta().y() / 120)
        scale = self.transform().m11()
        if min(0.025, scale) <= scale * factor <= max(30, scale):
            self.fit_active = False
            self.scale(factor, factor)
            if self.minimap is not None:
                self.minimap.sync()
        event.accept()

    def _rect(self, box):
        size = self.image_rect
        return QRectF((box.cx - box.width / 2) * size.width(), (box.cy - box.height / 2) * size.height(),
                      box.width * size.width(), box.height * size.height())

    def _box(self, class_id, rect):
        size = self.image_rect
        return Box(class_id, rect.center().x() / size.width(), rect.center().y() / size.height(),
                   rect.width() / size.width(), rect.height() / size.height())

    def _pin(self, point):
        return QPointF(min(max(point.x(), 0), self.image_rect.width()),
                       min(max(point.y(), 0), self.image_rect.height()))

    @staticmethod
    def _corners(rect):
        return (rect.topLeft(), rect.topRight(), rect.bottomRight(), rect.bottomLeft())

    def _hit(self, point):
        if not self.hidden:
            for index in reversed(range(len(self.boxes))):
                if self._rect(self.boxes[index]).contains(point):
                    return index
        return -1

    def mousePressEvent(self, event):
        if not self.has_image:
            return super().mousePressEvent(event)
        point = event.position().toPoint()
        mouse = event.button()
        if mouse in (Qt.MouseButton.MiddleButton, Qt.MouseButton.RightButton) or (
            mouse == Qt.MouseButton.LeftButton and self.space
        ):
            self.fit_active = False
            self.drag = ("pan", point, self.horizontalScrollBar().value(), self.verticalScrollBar().value())
            self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
            return
        if mouse != Qt.MouseButton.LeftButton or self.read_only:
            return super().mousePressEvent(event)
        scene_point = self.mapToScene(point)
        if self.draw_class is not None:
            if self.image_rect.contains(scene_point):
                self.drag = ("draw", scene_point, self.draw_class)
            return
        if self.selected >= 0 and not self.hidden:
            corners = self._corners(self._rect(self.boxes[self.selected]))
            for index, corner in enumerate(corners):
                if (self.mapFromScene(corner) - point).manhattanLength() <= 12:
                    self.drag = ("resize", self.selected, corners[(index + 2) % 4])
                    return
        index = self._hit(scene_point)
        self.select(index)
        if index >= 0:
            self.drag = ("move", index, scene_point, self._rect(self.boxes[index]))

    def mouseMoveEvent(self, event):
        if self.has_image and self.appearance.crosshair:
            self.pointer = event.position().toPoint()
            self.viewport().update()
        if self.drag:
            self._drag_to(event.position().toPoint())
            return
        super().mouseMoveEvent(event)

    def _drag_to(self, point):
        mode, *data = self.drag
        if mode == "pan":
            origin, horizontal, vertical = data
            delta = point - origin
            self.horizontalScrollBar().setValue(horizontal - delta.x())
            self.verticalScrollBar().setValue(vertical - delta.y())
            return
        scene_point = self.mapToScene(point)
        if mode == "draw":
            origin, class_id = data
            index = -1
            rect = QRectF(origin, self._pin(scene_point)).normalized()
        elif mode == "resize":
            index, anchor = data
            class_id = self.boxes[index].class_id
            rect = QRectF(anchor, self._pin(scene_point)).normalized()
        else:
            index, origin, original = data
            class_id = self.boxes[index].class_id
            rect = original.translated(scene_point - origin)
            rect.moveLeft(min(max(rect.left(), 0), self.image_rect.width() - rect.width()))
            rect.moveTop(min(max(rect.top(), 0), self.image_rect.height() - rect.height()))
        self.preview = index, class_id, rect
        self.viewport().update()

    def mouseReleaseEvent(self, event):
        if not self.drag:
            return super().mouseReleaseEvent(event)
        self._drag_to(event.position().toPoint())
        preview = self.preview
        self.drag, self.preview = None, None
        if preview is not None:
            index, class_id, rect = preview
            minimum = min(2.0, self.image_rect.width() / 2, self.image_rect.height() / 2)
            if rect.width() >= minimum and rect.height() >= minimum:
                box = self._box(class_id, rect)
                if index == -1:
                    self.boxes += (box,)
                    self.select(len(self.boxes) - 1)
                    self.boxes_changed.emit(self.boxes)
                elif box != self.boxes[index]:
                    self.boxes = self.boxes[:index] + (box,) + self.boxes[index + 1:]
                    self.boxes_changed.emit(self.boxes)
        self.set_draw_class(self.draw_class)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Space:
            self.space = True
        else:
            super().keyPressEvent(event)

    def keyReleaseEvent(self, event):
        if event.key() == Qt.Key.Key_Space:
            self.space = False
        else:
            super().keyReleaseEvent(event)

    def focusOutEvent(self, event):
        self.space = False
        super().focusOutEvent(event)

    def viewportEvent(self, event):
        if event.type() == QEvent.Type.Leave:
            self.pointer = None
            self.viewport().update()
        return super().viewportEvent(event)

    def drawBackground(self, painter, rect):
        painter.fillRect(rect, self.window().palette().color(QPalette.ColorRole.Window))

    def drawForeground(self, painter, rect):
        if not self.has_image:
            self._empty_state(painter)
            return
        if self.appearance.crosshair and self.pointer is not None:
            point = self.mapToScene(self.pointer)
            if self.image_rect.contains(point) and not (self.drag and self.drag[0] == "pan"):
                painter.save()
                for shade, width in ((QColor(0, 0, 0, 120), 2.5), (QColor(255, 255, 255, 210), 1)):
                    pen = QPen(shade, width)
                    pen.setCosmetic(True)
                    painter.setPen(pen)
                    painter.drawLine(QPointF(0, point.y()), QPointF(self.image_rect.width(), point.y()))
                    painter.drawLine(QPointF(point.x(), 0), QPointF(point.x(), self.image_rect.height()))
                painter.restore()
        if self.hidden:
            return
        scale = max(self.transform().m11(), .001)
        if self.preview:
            editing, class_id, preview_rect = self.preview
        else:
            editing = -2
        for index, box in enumerate(self.boxes):
            if index == editing:
                continue
            name = self.classes[box.class_id] if 0 <= box.class_id < len(self.classes) else str(box.class_id)
            self._overlay(painter, self._rect(box), box.class_id, name, scale, index == self.selected)
        for box in self.candidates:
            name = self.candidate_classes[box.class_id] if 0 <= box.class_id < len(self.candidate_classes) else str(box.class_id)
            self._overlay(painter, self._rect(box), box.class_id, f"{name} {box.score:.0%}", scale, candidate=True)
        if self.preview:
            self._overlay(painter, preview_rect, class_id, self.classes[class_id], scale, True)

    def _empty_state(self, painter):
        painter.save()
        painter.resetTransform()
        bounds = QRectF(self.viewport().rect())
        center = bounds.center()
        badge = QRectF(center.x() - 26, center.y() - 40, 52, 42)
        palette = self.window().palette()
        accent = palette.color(QPalette.ColorRole.Highlight)
        tint = QColor(accent)
        tint.setAlpha(16)
        painter.setBrush(tint)
        painter.setPen(QPen(accent, 1.6))
        painter.drawRoundedRect(badge, 6, 6)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        points = ((7, 32), (18, 20), (26, 27), (35, 17), (45, 31))
        painter.drawPolyline(QPolygonF([badge.topLeft() + QPointF(x, y) for x, y in points]))
        painter.drawEllipse(badge.topLeft() + QPointF(15, 11), 3, 3)
        painter.setPen(palette.color(QPalette.ColorRole.WindowText))
        message = QRectF(bounds.left() + 8, badge.bottom() + 12, bounds.width() - 16, 68)
        flags = int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop) | int(Qt.TextFlag.TextWordWrap)
        painter.drawText(message, flags, self.empty_message)
        painter.restore()

    def _overlay(self, painter, rect, class_id, name, scale, selected=False, candidate=False):
        color = QColor(BOX_COLORS[class_id % len(BOX_COLORS)])
        painter.save()
        painter.setBrush(Qt.BrushStyle.NoBrush)
        width = self.appearance.line_width + (1 if selected else 0)
        outline = QPen(QColor("#171a1e"), width + 1.5)
        outline.setCosmetic(True)
        painter.setPen(outline)
        painter.drawRect(rect)
        inside = QPen(color, width)
        inside.setCosmetic(True)
        if candidate:
            inside.setStyle(Qt.PenStyle.DashLine)
        painter.setPen(inside)
        painter.drawRect(rect)
        if selected and not self.read_only:
            painter.setBrush(color)
            size = 3.5 / scale
            for corner in self._corners(rect):
                painter.drawRect(QRectF(corner.x() - size, corner.y() - size, size * 2, size * 2))
        if selected or candidate or self.read_only or rect.width() * scale > 35:
            screen_rect = painter.worldTransform().mapRect(rect)
            painter.resetTransform()
            font = QFont(painter.font())
            font.setPixelSize(self.appearance.label_size)
            painter.setFont(font)
            metrics = QFontMetricsF(font)
            width = min(self.viewport().width(), metrics.horizontalAdvance(name) + 10)
            height = metrics.height() + 4
            left = min(max(0, screen_rect.left()), self.viewport().width() - width)
            top = screen_rect.top() - height if screen_rect.top() >= height else screen_rect.top()
            label = QRectF(left, top, width, height)
            background = QColor(self.appearance.background)
            background.setAlphaF(self.appearance.opacity / 100)
            painter.fillRect(label, background)
            painter.setPen(QColor(self.appearance.text_color))
            painter.drawText(label, Qt.AlignmentFlag.AlignCenter, metrics.elidedText(name, Qt.TextElideMode.ElideRight, width - 8))
        painter.restore()
