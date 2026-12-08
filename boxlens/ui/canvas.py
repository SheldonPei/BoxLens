"""Zoomable original-image canvas and interactive normalized rectangles."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QImageReader, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QFrame, QGraphicsScene, QGraphicsView

from ..data import Box


BOX_COLORS = ("#60cdff", "#7be477", "#ffe06b", "#ffa6d6", "#ffb583", "#bdb1ff", "#52e4cb")


class Canvas(QGraphicsView):
    selection_changed = Signal(int)
    boxes_changed = Signal(object)

    def __init__(self, *, read_only=False):
        super().__init__()
        self.setScene(QGraphicsScene(self))
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setBackgroundBrush(QColor("#171a1e"))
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

    @property
    def has_image(self):
        return not self.image_rect.isEmpty()

    def set_image(self, path, classes=()):
        self.scene().clear()
        self.image_rect = QRectF()
        self.classes = tuple(classes)
        self.boxes, self.candidates, self.selected = (), (), -1
        self.drag, self.preview = None, None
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

    def set_boxes_visible(self, visible):
        self.hidden = not visible
        self.viewport().update()

    def fit(self):
        self.fit_active = True
        if self.has_image:
            self.resetTransform()
            self.fitInView(self.image_rect, Qt.AspectRatioMode.KeepAspectRatio)
        self.viewport().update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.fit_active and self.has_image:
            self.fit()

    def wheelEvent(self, event):
        if not self.has_image or not event.angleDelta().y():
            super().wheelEvent(event)
            return
        factor = 1.18 ** (event.angleDelta().y() / 120)
        scale = self.transform().m11()
        if min(0.025, scale) <= scale * factor <= max(30, scale):
            self.fit_active = False
            self.scale(factor, factor)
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

    def drawForeground(self, painter, rect):
        if not self.has_image or self.hidden:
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

    def _overlay(self, painter, rect, class_id, name, scale, selected=False, candidate=False):
        color = QColor(BOX_COLORS[class_id % len(BOX_COLORS)])
        painter.save()
        painter.setBrush(Qt.BrushStyle.NoBrush)
        outline = QPen(QColor("#171a1e"), 5 if selected else 3.5)
        outline.setCosmetic(True)
        painter.setPen(outline)
        painter.drawRect(rect)
        inside = QPen(color, 2.5 if selected else 1.5)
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
            font = QFont(painter.font())
            font.setPixelSize(max(1, round(12 / scale)))
            painter.setFont(font)
            width = painter.fontMetrics().horizontalAdvance(name) + 8 / scale
            height = painter.fontMetrics().height() + 3 / scale
            top = rect.top() - height if rect.top() >= height else rect.top()
            label = QRectF(rect.left(), top, width, height)
            painter.fillRect(label, color)
            painter.setPen(QColor("#151515"))
            painter.drawText(label, Qt.AlignmentFlag.AlignCenter, name)
        painter.restore()
