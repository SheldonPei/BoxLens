"""Interactive image canvas shared by manual annotation and AI review."""

from __future__ import annotations

from collections import OrderedDict
import math
import tkinter as tk
from tkinter import font

from PIL import Image, ImageColor, ImageOps, ImageTk

from ..data import Box
from .common import FONT, color


BOX_COLORS = ("#60cdff", "#7be477", "#ffe06b", "#ffa6d6", "#ffb583", "#bdb1ff", "#52e4cb")


class Canvas(tk.Canvas):
    def __init__(self, parent, *, read_only=False, on_selected=None, on_changed=None):
        super().__init__(parent, bd=0, highlightthickness=0, width=1, height=1,
                         background=color("canvas"), takefocus=True)
        self.read_only = read_only
        self.on_selected, self.on_changed = on_selected, on_changed
        self.empty_title = "预测画布" if read_only else "标注画布"
        self.empty_message = ""
        self._image = None
        self._photo = None
        self._label_cache = OrderedDict()
        self._visible_labels = []
        self.classes = self.candidate_classes = ()
        self.boxes = self.candidates = ()
        self.selected = -1
        self.draw_class = None
        self.boxes_visible = True
        self.scale = 1.0
        self.left = self.top = 0.0
        self.fit_active = True
        self.space = False
        self.drag = self.preview = self.pointer = None
        self._redraw_id = None
        self._view_dirty = True
        self._label_font = font.Font(root=self, family=FONT)
        self.apply_preferences({})
        for event, callback in (
            ("<Configure>", self._resize), ("<Motion>", self._move_pointer),
            ("<Leave>", self._leave), ("<ButtonPress-1>", self._press),
            ("<B1-Motion>", self._move_pointer), ("<ButtonRelease-1>", self._release),
            ("<MouseWheel>", self._wheel), ("<Button-4>", self._wheel), ("<Button-5>", self._wheel),
            ("<KeyPress-space>", self._pan_key), ("<KeyRelease-space>", self._pan_key),
            ("<FocusOut>", self._pan_key),
        ):
            self.bind(event, callback)
        for number in (2, 3):
            self.bind(f"<ButtonPress-{number}>", self._pan_start)
            self.bind(f"<B{number}-Motion>", self._move_pointer)
            self.bind(f"<ButtonRelease-{number}>", self._release)

    @property
    def has_image(self):
        return self._image is not None

    @property
    def image_bounds(self):
        width, height = self._image.size if self.has_image else (0, 0)
        return self.left, self.top, width * self.scale, height * self.scale

    def set_empty_message(self, message):
        self.empty_message = message
        self._request_redraw(view=True)

    def apply_preferences(self, settings):
        def number(key, conversion, default, low, high):
            try:
                value = conversion(settings.get(key, default))
            except (TypeError, ValueError, OverflowError):
                return default
            return value if low <= value <= high else default

        def hex_color(key, default):
            try:
                return ImageColor.getrgb(settings.get(key, default))[:3]
            except (ValueError, TypeError, AttributeError):
                return ImageColor.getrgb(default)

        self.crosshair = bool(settings.get("crosshair", True))
        self.line_width = number("line_width", float, 2.0, .5, 8)
        self._label_font.configure(size=-number("label_size", int, 13, 8, 40))
        self.label_foreground = "#%02x%02x%02x" % hex_color("label_foreground", "#ffffff")
        opacity = number("label_opacity", int, 85, 0, 100)
        self.label_background = (*hex_color("label_background", "#20252d"), round(opacity * 2.55))
        self.configure(background=color("canvas"))
        self._request_redraw(view=True)

    def set_image(self, path, classes=()):
        if self._image is not None:
            self._image.close()
        self._image = None
        self.classes = tuple(classes)
        self.boxes = self.candidates = ()
        self.selected = -1
        self.drag = self.preview = self.pointer = None
        if path is not None:
            try:
                with Image.open(path) as image:
                    self._image = ImageOps.exif_transpose(image).convert("RGB")
            except (OSError, ValueError, Image.DecompressionBombError):
                self._image = None
        self.fit()

    def set_boxes(self, boxes):
        self.boxes = tuple(boxes)
        if self.selected >= len(self.boxes):
            self.select(-1)
        self._request_redraw()

    def set_candidates(self, boxes, classes):
        self.candidates = tuple(boxes)
        self.candidate_classes = tuple(classes)
        self._request_redraw()

    def select(self, index):
        index = index if 0 <= index < len(self.boxes) else -1
        if index != self.selected:
            self.selected = index
            if self.on_selected is not None:
                self.on_selected(index)
            self._request_redraw()

    def set_draw_class(self, class_id):
        self.draw_class = class_id
        self.configure(cursor="crosshair" if class_id is not None else "")

    def set_boxes_visible(self, visible):
        self.boxes_visible = visible
        self._request_redraw()

    def fit(self):
        self.fit_active = True
        if self.has_image:
            width, height = self._image.size
            available_w, available_h = self.winfo_width(), self.winfo_height()
            self.scale = min(max(1, available_w - 24) / width, max(1, available_h - 24) / height)
            self.left = (available_w - width * self.scale) / 2
            self.top = (available_h - height * self.scale) / 2
        self._request_redraw(view=True)

    def _resize(self, _event):
        if self.has_image and self.fit_active:
            self.fit()
        else:
            self._request_redraw(view=True)

    def _wheel(self, event):
        if not self.has_image:
            return
        if event.num in (4, 5):
            steps = 1 if event.num == 4 else -1
        else:
            steps = event.delta / 120
        scale = self.scale
        self.scale = min(max(scale * (1.18 ** steps), min(.025, scale)), max(30, scale))
        ratio = self.scale / scale
        self.left = event.x - (event.x - self.left) * ratio
        self.top = event.y - (event.y - self.top) * ratio
        self.fit_active = False
        self._request_redraw(view=True)
        return "break"

    def _normalized(self, x, y):
        left, top, width, height = self.image_bounds
        return (x - left) / width, (y - top) / height

    @staticmethod
    def _rect(box):
        return (box.cx - box.width / 2, box.cy - box.height / 2,
                box.cx + box.width / 2, box.cy + box.height / 2)

    def _project(self, rect):
        x1, y1, x2, y2 = rect
        left, top, width, height = self.image_bounds
        return left + width * x1, top + height * y1, left + width * x2, top + height * y2

    def _pan_key(self, event):
        self.space = event.type == tk.EventType.KeyPress

    def _pan_start(self, event):
        if self.has_image:
            self.focus_set()
            self.fit_active = False
            self.drag = "pan", event.x, event.y, self.left, self.top
            self.configure(cursor="fleur")

    def _press(self, event):
        self.focus_set()
        if not self.has_image:
            return
        if self.space:
            self._pan_start(event)
            return
        if self.read_only:
            return
        x, y = self._normalized(event.x, event.y)
        if self.draw_class is not None:
            if 0 <= x <= 1 and 0 <= y <= 1:
                self.drag = "draw", self.draw_class, x, y
            return
        if not self.boxes_visible:
            return
        if self.selected >= 0:
            box = self.boxes[self.selected]
            x1, y1, x2, y2 = self._rect(box)
            for corner in ((x1, y1, x2, y2), (x1, y2, x2, y1), (x2, y1, x1, y2), (x2, y2, x1, y1)):
                px, py, _, _ = self._project(corner)
                if abs(px - event.x) <= 7 and abs(py - event.y) <= 7:
                    self.drag = "resize", self.selected, box.class_id, corner[2], corner[3]
                    return
        for index in range(len(self.boxes) - 1, -1, -1):
            box = self.boxes[index]
            x1, y1, x2, y2 = self._rect(box)
            if x1 <= x <= x2 and y1 <= y <= y2:
                self.select(index)
                self.drag = "move", index, box, x, y
                break
        else:
            self.select(-1)

    def _move_pointer(self, event):
        self.pointer = event.x, event.y
        if self.drag is not None:
            self._drag_to(event.x, event.y)
        elif self.crosshair:
            self._draw_pointer()

    def _leave(self, _event):
        self.pointer = None
        self._draw_pointer()

    def _drag_to(self, sx, sy):
        mode, *data = self.drag
        if mode == "pan":
            x, y, left, top = data
            self.left, self.top = left + sx - x, top + sy - y
            self._request_redraw(view=True)
            return
        x, y = self._normalized(sx, sy)
        if mode == "move":
            index, box, origin_x, origin_y = data
            x1, y1, _, _ = self._rect(box)
            x1 = min(max(x1 + x - origin_x, 0), 1 - box.width)
            y1 = min(max(y1 + y - origin_y, 0), 1 - box.height)
            self.preview = index, box.class_id, (x1, y1, x1 + box.width, y1 + box.height)
        else:
            index, class_id, ax, ay = (-1, *data) if mode == "draw" else data
            x, y = min(max(x, 0), 1), min(max(y, 0), 1)
            self.preview = index, class_id, (min(ax, x), min(ay, y), max(ax, x), max(ay, y))
        self._request_redraw()

    def _release(self, event):
        if self.drag is None:
            return
        self._drag_to(event.x, event.y)
        preview = self.preview
        self.drag = self.preview = None
        self.set_draw_class(self.draw_class)
        self._request_redraw()
        if preview is None:
            return
        index, class_id, (x1, y1, x2, y2) = preview
        width, height = self._image.size
        minimum = min(2, width / 2, height / 2)
        if (x2 - x1) * width < minimum or (y2 - y1) * height < minimum:
            return
        box = Box(class_id, (x1 + x2) / 2, (y1 + y2) / 2, x2 - x1, y2 - y1)
        if index == -1:
            index = len(self.boxes)
            self.boxes += (box,)
        else:
            original = self.boxes[index]
            if all(math.isclose(a, b, abs_tol=1e-10) for a, b in zip(self._rect(original), (x1, y1, x2, y2))):
                return
            self.boxes = self.boxes[:index] + (box,) + self.boxes[index + 1:]
        self.select(index)
        if self.on_changed is not None:
            self.on_changed(self.boxes)

    def _request_redraw(self, *, view=False):
        self._view_dirty |= view
        if self._redraw_id is None:
            self._redraw_id = self.after_idle(self._redraw)

    def _redraw(self):
        self._redraw_id = None
        if self._view_dirty:
            self._view_dirty = False
            self.delete("view")
            self._photo = None
            if self.has_image:
                self._draw_image()
            else:
                self._draw_empty()
        self._draw_pointer()
        self.delete("boxes")
        self._visible_labels.clear()
        if not self.has_image or not self.boxes_visible:
            return
        editing = self.preview[0] if self.preview else -2
        for index, box in enumerate(self.boxes):
            if index != editing:
                self._draw_box(self._rect(box), box.class_id, self._class_name(self.classes, box.class_id),
                               selected=index == self.selected)
        for box in self.candidates:
            name = self._class_name(self.candidate_classes, box.class_id)
            self._draw_box(self._rect(box), box.class_id, f"{name} {box.score:.0%}", candidate=True)
        if self.preview:
            _, class_id, rect = self.preview
            self._draw_box(rect, class_id, self._class_name(self.classes, class_id), selected=True)

    def _draw_image(self):
        left, top, width, height = self.image_bounds
        x1, y1 = max(0, round(left)), max(0, round(top))
        x2 = min(self.winfo_width(), round(left + width))
        y2 = min(self.winfo_height(), round(top + height))
        if x2 <= x1 or y2 <= y1:
            return
        source_w, source_h = self._image.size
        extent = (max(0, (x1 - left) / self.scale), max(0, (y1 - top) / self.scale),
                  min(source_w, (x2 - left) / self.scale), min(source_h, (y2 - top) / self.scale))
        rendered = self._image.transform((x2 - x1, y2 - y1), Image.Transform.EXTENT, extent, Image.Resampling.BICUBIC)
        self._photo = ImageTk.PhotoImage(rendered, master=self)
        item = self.create_image(x1, y1, image=self._photo, anchor="nw", tags="view")
        self.tag_lower(item)

    def _draw_empty(self):
        width, height = self.winfo_width(), self.winfo_height()
        grid = color("canvas_grid")
        for column in range(width // 2 % 28, width, 28):
            self.create_line(column, 0, column, height, fill=grid, tags="view")
        for row in range(height // 2 % 28, height, 28):
            self.create_line(0, row, width, row, fill=grid, tags="view")

        x, y = width / 2, height / 2 - 25
        outline = color("primary")
        half = min(width // 2, 153)
        self.create_rectangle(x - half, y - 30, x + half, y + 79, fill=color("canvas"), outline="", tags="view")
        self.create_rectangle(x - 25, y - 19, x + 25, y + 19, width=1.3,
                              outline=grid, fill=color("selected"), tags="view")
        for dx, dy in ((-1, -1), (1, -1), (-1, 1), (1, 1)):
            self.create_line(x + 15 * dx, y + 19 * dy, x + 25 * dx, y + 19 * dy,
                             x + 25 * dx, y + 10 * dy, fill=outline, width=2, tags="view")
        self.create_oval(x - 12, y - 9, x - 6, y - 3, outline=outline, tags="view")
        self.create_line(x - 16, y + 10, x - 5, y + 1, x + 2, y + 6, x + 11, y - 4,
                         x + 17, y + 8, fill=outline, width=1.4, tags="view")
        self.create_text(x, y + 32, text=self.empty_title, fill=color("text"),
                         font=(FONT, 12, "bold"), tags="view")
        self.create_text(x, y + 56, text=self.empty_message, fill=color("muted"),
                         font=(FONT, 10), width=max(50, 2 * half - 18), justify="center", tags="view")

    def _draw_pointer(self):
        self.delete("guide")
        if not self.has_image or not self.crosshair or self.pointer is None or (self.drag and self.drag[0] == "pan"):
            return
        x, y = self.pointer
        left, top, width, height = self.image_bounds
        if left <= x <= left + width and top <= y <= top + height:
            for ink, thickness in (("#26333e", 2), ("#ffffff", 1)):
                self.create_line(left, y, left + width, y, width=thickness, fill=ink, tags="guide")
                self.create_line(x, top, x, top + height, width=thickness, fill=ink, tags="guide")
            self.tag_raise("boxes")

    @staticmethod
    def _class_name(classes, class_id):
        return classes[class_id] if 0 <= class_id < len(classes) else str(class_id)

    def _draw_box(self, rect, class_id, name, *, selected=False, candidate=False):
        x1, y1, x2, y2 = self._project(rect)
        screen_w, screen_h = self.winfo_width(), self.winfo_height()
        if x1 >= screen_w or y1 >= screen_h or x2 < 0 or y2 < 0:
            return
        ink = BOX_COLORS[class_id % len(BOX_COLORS)]
        width = self.line_width + (1 if selected else 0)
        self.create_rectangle(x1, y1, x2, y2, width=width + 1.5, outline="#171a1e", tags="boxes")
        self.create_rectangle(x1, y1, x2, y2, width=width, outline=ink,
                              dash=(5, 4) if candidate else (), tags="boxes")
        if selected and not self.read_only:
            for x, y in ((x1, y1), (x1, y2), (x2, y1), (x2, y2)):
                self.create_rectangle(x - 4, y - 4, x + 4, y + 4, fill=ink,
                                      outline="#171a1e", tags="boxes")
        if selected or candidate or self.read_only or x2 - x1 > 35:
            self._draw_label(name, x1, y1, screen_w)

    def _draw_label(self, name, x, y, screen_w):
        available = max(0, screen_w - 10)
        if self._label_font.measure(name) > available:
            end = len(name)
            while end and self._label_font.measure(name[:end] + "…") > available:
                end -= 1
            name = name[:end] + "…" if available >= self._label_font.measure("…") else ""
        width = self._label_font.measure(name) + 10
        height = self._label_font.metrics("linespace") + 4
        x = min(max(0, round(x)), max(0, screen_w - width))
        y = max(0, round(y - height if y >= height else y))
        if self.label_background[3]:
            key = width, height, self.label_background
            if key not in self._label_cache:
                fill = Image.new("RGBA", (width, height), self.label_background)
                self._label_cache[key] = ImageTk.PhotoImage(fill, master=self)
            self._label_cache.move_to_end(key)
            photo = self._label_cache[key]
            self.create_image(x, y, image=photo, anchor="nw", tags="boxes")
            self._visible_labels.append(photo)
            if len(self._label_cache) > 128:
                self._label_cache.popitem(last=False)
        self.create_text(x + 5, y + height / 2, text=name, anchor="w", fill=self.label_foreground,
                         font=self._label_font, tags="boxes")

    def destroy(self):
        if self._redraw_id is not None:
            self.after_cancel(self._redraw_id)
        if self.has_image:
            self._image.close()
        super().destroy()
