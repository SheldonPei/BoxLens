"""Browse image recognition results without keeping full-resolution previews in memory."""

from __future__ import annotations

from collections import defaultdict
import tkinter as tk
from tkinter import font as tkfont

import customtkinter as ctk
from PIL import Image, ImageOps, ImageTk

from .canvas import Canvas
from .common import COLORS, FONT, Table, button, color, combo, dialog, entry, frame, label


_THUMBNAIL_SIZES = {"缩略图": 124, "小图标": 86, "大图标": 168, "分类": 124}
_VIEWS = ("缩略图", "列表", "详细信息", "小图标", "大图标", "分类")
_STATES = ("全部状态", "有目标", "无目标", "失败")
_ALL_CLASSES = "全部类别"
_EMPTY = "识别图片后在此查看结果。"
_NO_MATCHES = "没有符合筛选条件的图片。"
_PAGE_SIZE = 48


class RecognitionResults(ctk.CTkFrame):
    def __init__(self, parent):
        super().__init__(parent, width=1, height=1, fg_color="transparent", corner_radius=0)
        self._items = []
        self._names = {}
        self._class_values = {}
        self._matched = []
        self._groups = defaultdict(list)
        self._positions = {}
        self._selection = None
        self._page = 0
        self._zoom = None
        self._viewer = None
        self._filter_id = self._render_id = None
        self._painted = None
        self._outlines, self._photos = {}, {}

        controls = frame(self)
        controls.pack(fill="x", pady=(0, 7))
        controls.grid_columnconfigure(1, weight=1)
        self.view = combo(controls, _VIEWS, width=91, command=self._change_view)
        search = frame(controls)
        label(search, "搜索", kind="caption").pack(side="left", padx=(1, 5))
        self.search = entry(search, width=55, placeholder_text="文件名或类别")
        self.search.pack(side="left", fill="x", expand=True)
        self.status_filter = combo(controls, _STATES, width=92, command=self._change_filters)
        self.class_filter = combo(controls, (_ALL_CLASSES,), width=112, command=self._change_filters)
        clear = button(controls, "清除", self._clear_filters, kind="flat", width=44)
        for index, control in enumerate((self.view, search, self.status_filter, self.class_filter, clear)):
            control.grid(row=0, column=index, sticky="ew", padx=(0, 5) if index < 4 else 0)
        for event in ("<KeyRelease>", "<<Paste>>", "<<Cut>>"):
            self.search.bind(event, self._debounce_filter)

        bottom = frame(self)
        bottom.pack(side="bottom", fill="x", pady=(5, 0))
        self.previous = button(bottom, "上一页", lambda: self._change_page(-1), kind="flat", width=57, height=26)
        self.next = button(bottom, "下一页", lambda: self._change_page(1), kind="flat", width=57, height=26)
        self.next.pack(side="right")
        self.previous.pack(side="right", padx=(0, 4))
        self.count = label(bottom, kind="caption")
        self.count.pack(side="left")
        self.detail = label(self, kind="caption", width=1, anchor="w", justify="left")
        self.detail.pack(side="bottom", fill="x", pady=(4, 0))

        body = frame(self)
        body.pack(fill="both", expand=True)
        body.grid_rowconfigure(0, weight=1)
        body.grid_columnconfigure(0, weight=1)
        self.table = Table(body, ("文件", "目标", "状态", "耗时", "类别"), (145, 56, 58, 85, 135), height=3)
        self.table.grid(row=0, column=0, sticky="nsew")
        self.table.tree.bind("<<TreeviewSelect>>", self._select_row)
        self.table.tree.bind("<Double-Button-1>", self._open_row)
        self.table.tree.bind("<Return>", self._open_row)

        grid = frame(body, fg_color=COLORS["panel"])
        grid.grid(row=0, column=0, sticky="nsew")
        grid.grid_rowconfigure(0, weight=1)
        grid.grid_columnconfigure(0, weight=1)
        self._grid = grid
        self.canvas = tk.Canvas(grid, bd=0, highlightthickness=0, width=1, height=1,
                                yscrollincrement=28, background=color("panel"), takefocus=True)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        scroll = ctk.CTkScrollbar(grid, command=self.canvas.yview, width=10, height=1,
                                  button_color=COLORS["line"], button_hover_color=COLORS["muted"])
        scroll.grid(row=0, column=1, sticky="ns")
        self.canvas.configure(yscrollcommand=scroll.set)
        self._thumbnail_font = tkfont.Font(root=self.canvas, family=FONT, size=10)
        self.canvas.bind("<Configure>", self._queue_render)
        for event in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            self.canvas.bind(event, self._wheel)
        self.canvas.bind("<Button-1>", self._select_thumbnail)
        self.canvas.bind("<Double-Button-1>", self._open_thumbnail)
        self.canvas.bind("<Return>", lambda _event: self._open_viewer())
        self.canvas.bind("<Left>", lambda _event: self._move_selection(-1))
        self.canvas.bind("<Right>", lambda _event: self._move_selection(1))
        self.reset({})

    def reset(self, names):
        self._close_viewer()
        self._items.clear()
        self._names = dict(names)
        self._photos.clear()
        self._painted = None
        self._sync_class_filter()
        self._clear_filters()

    def add_results(self, items):
        old_names = len(self._names)
        for item in items:
            index = len(self._items)
            self._items.append(item)
            for detection in item.detections:
                self._names.setdefault(detection.class_id, detection.label)
            self._index_result(index, item)
        if len(self._names) != old_names:
            self._sync_class_filter()
        self._queue_render()

    def finish(self):
        if self._filter_id is not None:
            self._change_filters()
        else:
            self._cancel_pending("_render_id")
            self._render()

    def apply_preferences(self):
        self.canvas.configure(background=color("panel"))
        if self._viewer is not None:
            self._viewer.canvas.apply_preferences({"crosshair": False})
        self._painted = None
        self._queue_render()

    def _sync_class_filter(self):
        self._class_values = {f"{index} · {name}": index for index, name in sorted(self._names.items())}
        self.class_filter.configure(values=[_ALL_CLASSES, *self._class_values])

    def _index_result(self, index, item):
        query, status, class_id = self._filters
        item_status = "失败" if item.error else ("有目标" if item.detections else "无目标")
        if status != _STATES[0] and status != item_status:
            return
        if class_id is not None and all(detection.class_id != class_id for detection in item.detections):
            return
        if (query and query not in item.path.name.casefold()
                and not any(query in detection.label.casefold() for detection in item.detections)):
            return
        group = (item_status if item_status != "有目标" else
                 min(detection.class_id for detection in item.detections))
        self._positions[index] = len(self._matched), group, len(self._groups[group])
        self._matched.append(index)
        self._groups[group].append(index)

    def _debounce_filter(self, *_args):
        self._cancel_pending("_filter_id")
        self._filter_id = self.after(130, self._change_filters)

    def _change_filters(self, _value=None):
        self._cancel_pending("_filter_id")
        self._matched.clear()
        self._groups.clear()
        self._positions.clear()
        self._filters = (self.search.get().strip().casefold(), self.status_filter.get(),
                         self._class_values.get(self.class_filter.get()))
        for index, item in enumerate(self._items):
            self._index_result(index, item)
        self._selection = self._selection if self._selection in self._positions else None
        if self._selection is None:
            self._close_viewer()
        self._page = self._position(self._selection) // _PAGE_SIZE if self._selection is not None else 0
        self._update_detail()
        self._scroll_to_top()
        self._queue_render()

    def _clear_filters(self):
        self.search.delete(0, "end")
        self.status_filter.set(_STATES[0])
        self.class_filter.set(_ALL_CLASSES)
        self._change_filters()

    def _group_order(self):
        return sorted(self._groups, key=lambda group: (isinstance(group, str), group))

    def _position(self, index):
        position, group, within_group = self._positions[index]
        if self.view.get() != "分类":
            return position
        groups = self._group_order()
        return within_group + sum(len(self._groups[key]) for key in groups[:groups.index(group)])

    def _visible_items(self, start, count):
        if self.view.get() != "分类":
            yield from ((None, index) for index in self._matched[start:start + count])
            return
        for group in self._group_order():
            indices = self._groups[group]
            if start >= len(indices):
                start -= len(indices)
                continue
            for index in indices[start:start + count]:
                yield group, index
            count -= len(indices) - start
            if count <= 0:
                return
            start = 0

    def _change_view(self, _value):
        self._zoom = None
        self._page = self._position(self._selection) // _PAGE_SIZE if self._selection is not None else 0
        self._scroll_to_top()
        self._queue_render()

    def _change_page(self, offset):
        self._page += offset
        self._scroll_to_top()
        self._queue_render()

    def _scroll_to_top(self):
        self.canvas.yview_moveto(0)
        self.table.tree.yview_moveto(0)

    def _queue_render(self, _event=None):
        if self._render_id is None:
            self._render_id = self.after(35, self._render)

    def _render(self):
        self._render_id = None
        matched = len(self._matched)
        pages = max(1, (matched + _PAGE_SIZE - 1) // _PAGE_SIZE)
        self._page = min(max(0, self._page), pages - 1)
        self.previous.configure(state="normal" if self._page else "disabled")
        self.next.configure(state="normal" if self._page < pages - 1 else "disabled")
        self.count.configure(text=f"{matched:,} / {len(self._items):,} 张  ·  第 {self._page + 1} / {pages} 页")
        if self._selection is None:
            self.detail.configure(text="双击结果查看大图" if matched else "")
        view = self.view.get()
        rows = tuple(self._visible_items(self._page * _PAGE_SIZE, _PAGE_SIZE))
        size = self._zoom or _THUMBNAIL_SIZES.get(view)
        geometry = (self.canvas.winfo_width(), self.canvas.winfo_height()) if size else ()
        snapshot = view, size, geometry, rows, bool(self._items)
        if self._painted == snapshot:
            return
        self._painted = snapshot
        if size:
            self._grid.tkraise()
            self._draw_thumbnails(rows, size)
        else:
            self.table.tkraise()
            self.table.tree.configure(displaycolumns=("0", "1", "2") if view == "列表" else "#all")
            self.table.set_rows((self._table_row(self._items[index]) for _, index in rows),
                                (index for _, index in rows))
            self.table.set_empty(_NO_MATCHES if self._items else _EMPTY)
            if self._selection is not None:
                self.table.select(self._selection)

    @staticmethod
    def _table_row(item):
        return (item.path.name, len(item.detections), "失败" if item.error else "成功",
                f"{item.elapsed_ms:.1f} ms" if not item.error else "—",
                "、".join(dict.fromkeys(detection.label for detection in item.detections)))

    def _draw_thumbnails(self, rows, size):
        canvas = self.canvas
        scroll = canvas.yview()[0]
        width = canvas.winfo_width()
        scale = self._get_widget_scaling()
        tile_width = min(max(1, width - 12), round((size + 14) * scale))
        image_height = round(size * .72 * scale)
        tile_height = image_height + round(48 * scale)
        gap = max(5, round(8 * scale))
        columns = max(1, (width - gap) // (tile_width + gap))
        left = max(0, (width - columns * tile_width - (columns - 1) * gap) // 2)
        canvas.delete("all")
        self._outlines.clear()
        photos = {}
        y, column = gap, 0
        previous_group = None
        if not rows:
            canvas.create_text(width / 2, max(20, canvas.winfo_height() * .48),
                               text=_NO_MATCHES if self._items else _EMPTY, fill=color("muted"), font=(FONT, 11))
        for group, index in rows:
            if group != previous_group:
                if column:
                    y += tile_height + gap
                    column = 0
                name = self._names.get(group, group)
                canvas.create_text(left + 2, y + 2, text=name, anchor="nw", fill=color("muted"), font=(FONT, 11, "bold"))
                y += round(24 * scale)
                previous_group = group
            x = left + column * (tile_width + gap)
            key = index, tile_width, image_height
            photo = self._draw_thumbnail(index, x, y, tile_width, tile_height, image_height, self._photos.get(key))
            if photo is not None:
                photos[key] = photo
            column += 1
            if column == columns:
                column = 0
                y += tile_height + gap
        self._photos = photos
        canvas.configure(scrollregion=(0, 0, width, max(canvas.winfo_height(), y + (tile_height + gap if column else 0))))
        canvas.yview_moveto(scroll)

    def _draw_thumbnail(self, index, x, y, width, height, image_height, photo):
        item = self._items[index]
        tag = f"result-{index}"
        canvas = self.canvas
        self._outlines[index] = canvas.create_rectangle(x, y, x + width, y + height,
                                                       fill=color("subtle"), outline=self._border(index), tags=tag)
        center_x = x + width / 2
        if photo is None and item.thumbnail is not None:
            with ImageOps.contain(item.thumbnail, (max(1, width - 12), image_height), Image.Resampling.BILINEAR) as image:
                photo = ImageTk.PhotoImage(image, master=canvas)
        if photo is not None:
            canvas.create_image(center_x, y + 5 + image_height / 2, image=photo, tags=tag)
        else:
            canvas.create_text(center_x, y + image_height / 2, text="无法识别" if item.error else "无预览",
                               fill=color("muted"), font=self._thumbnail_font, tags=tag)
        caption = self._fit_caption(item.path.name, width - 10)
        canvas.create_text(center_x, y + image_height + (height - image_height) * .38, text=caption,
                           fill=color("text"), font=self._thumbnail_font, tags=tag)
        canvas.create_text(center_x, y + image_height + (height - image_height) * .73,
                           text="失败" if item.error else f"{len(item.detections)} 个目标",
                           fill=color("danger" if item.error else "muted"), font=self._thumbnail_font, tags=tag)
        return photo

    def _fit_caption(self, caption, width):
        measure = self._thumbnail_font.measure
        if measure(caption) <= width:
            return caption

        def shortened(count):
            split = len(caption) - count // 2
            return f"{caption[:(count + 1) // 2]}…{caption[split:]}"

        low, high = 0, len(caption)
        while high - low > 1:
            length = (low + high) // 2
            if measure(shortened(length)) <= width:
                low = length
            else:
                high = length
        return shortened(low)

    def _border(self, index):
        return color("primary" if index == self._selection else "line")

    def _wheel(self, event):
        direction = -1 if event.num == 4 or (event.num != 5 and event.delta > 0) else 1
        if event.state & 0x0004:
            size = self._zoom or _THUMBNAIL_SIZES[self.view.get()]
            self._zoom = max(64, min(250, size - direction * 16))
            self._queue_render()
        else:
            self.canvas.yview_scroll(direction * max(1, abs(event.delta) // 120) * 3, "units")
        return "break"

    def _thumbnail_index(self):
        for tag in self.canvas.gettags("current"):
            if tag.startswith("result-"):
                return int(tag.removeprefix("result-"))
        return None

    def _select_thumbnail(self, _event):
        self.canvas.focus_set()
        self._select(self._thumbnail_index())

    def _open_thumbnail(self, _event):
        index = self._thumbnail_index()
        if index is not None:
            self._select(index)
            self._open_viewer()

    def _select_row(self, _event):
        keys = self.table.selected_keys()
        if keys:
            self._select(keys[0])

    def _open_row(self, event):
        if event.type == tk.EventType.ButtonPress:
            key = self.table.keys.get(self.table.tree.identify_row(event.y))
            if key is None:
                return
            self._select(key)
        self._open_viewer()

    def _select(self, index):
        if index is None or index == self._selection or index not in self._positions:
            return
        previous, self._selection = self._selection, index
        for changed in (previous, index):
            if changed in self._outlines:
                self.canvas.itemconfigure(self._outlines[changed], outline=self._border(changed))
        self._update_detail()
        if self._viewer is not None:
            self._viewer.show(self._items[index])

    def _update_detail(self):
        item = self._items[self._selection] if self._selection is not None else None
        message = f"{item.path.name}  ·  {item.error or f'{len(item.detections)} 个目标 · {item.elapsed_ms:.1f} ms'}" if item else ""
        available = max(260, self.winfo_width() - 10)
        if len(message) > 230:
            message = message[:227] + "…"
        self.detail.configure(text=message, wraplength=available,
                              text_color=COLORS["danger" if item and item.error else "muted"])

    def _open_viewer(self):
        if self._selection is None:
            return
        if self._viewer is None:
            self._viewer = _ResultViewer(self, self._move_selection, self._close_viewer)
        self._viewer.show(self._items[self._selection])
        self._viewer.window.lift()
        self._viewer.canvas.focus_set()

    def _move_selection(self, offset):
        if self._selection is None or not self._matched:
            return "break"
        position = (self._position(self._selection) + offset) % len(self._matched)
        _, index = next(self._visible_items(position, 1))
        self._select(index)
        page = position // _PAGE_SIZE
        if page != self._page:
            self._page = page
            self._scroll_to_top()
            self._queue_render()
        if self.view.get() not in _THUMBNAIL_SIZES:
            self.table.select(index)
        return "break"

    def _close_viewer(self):
        if self._viewer is not None:
            self._viewer.window.destroy()
            self._viewer = None

    def _cancel_pending(self, name):
        callback = getattr(self, name)
        if callback is not None:
            self.after_cancel(callback)
            setattr(self, name, None)

    def destroy(self):
        self._cancel_pending("_filter_id")
        self._cancel_pending("_render_id")
        self._close_viewer()
        self._photos.clear()
        super().destroy()


class _PreviewCanvas(Canvas):
    def show(self, image, message):
        if self._image is not None:
            self._image.close()
        self._image = image
        self.drag = self.pointer = None
        self.configure(cursor="")
        self.set_empty_message(message)
        self.fit()


class _ResultViewer:
    def __init__(self, parent, move, close):
        self.window = dialog(parent, "识别结果", "900x660")
        self.window.minsize(360, 300)
        self.window.protocol("WM_DELETE_WINDOW", close)
        self.window.bind("<Escape>", lambda _event: close())
        self.window.bind("<Left>", lambda _event: move(-1))
        self.window.bind("<Right>", lambda _event: move(1))
        actions = frame(self.window)
        actions.pack(side="bottom", fill="x", padx=10, pady=8)
        self.canvas = _PreviewCanvas(self.window, read_only=True)
        self.canvas.empty_title = "识别结果"
        self.canvas.apply_preferences({"crosshair": False})
        self.canvas.bind("<ButtonPress-1>", self.canvas._pan_start)
        self.canvas.pack(fill="both", expand=True)
        button(actions, "上一张", lambda: move(-1), width=68).pack(side="left")
        button(actions, "下一张", lambda: move(1), width=68).pack(side="left", padx=6)
        button(actions, "适应窗口", self.canvas.fit, width=83).pack(side="right")
        label(actions, "滚轮缩放 · 拖动平移", kind="caption").pack(side="right", padx=10)
        self._shown = None

    def show(self, item):
        if self._shown is item:
            return
        self._shown = item
        self.window.title(f"识别结果 · {item.path.name}")
        message = item.error or "无法打开识别结果。"
        image = None
        if item.thumbnail is not None or not item.error:
            try:
                image = item.open_image()
            except (OSError, ValueError, RuntimeError, SyntaxError, Image.DecompressionBombError) as error:
                message = str(error)
        self.canvas.show(image, message)
