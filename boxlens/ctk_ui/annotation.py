"""Manual bounding-box annotation and dockable image workspaces."""

from __future__ import annotations

from dataclasses import dataclass, replace
import re
import tkinter as tk
from tkinter import messagebox, ttk

import customtkinter as ctk

from .canvas import Canvas
from .common import (
    COLORS, ISSUE_NAMES, LABEL_NAMES, SPLIT_NAMES, Page, Table, button, card, check, color,
    combo, entry, frame, label, segmented,
)


SHORTCUTS = {
    "previous": ("上一张图片", "PgUp"), "next": ("下一张图片", "PgDown"),
    "save": ("保存标注", "Ctrl+S"), "undo": ("撤销修改", "Ctrl+Z"),
    "draw": ("绘制矩形框", "R"), "delete": ("删除选中框", "Del"),
    "fit": ("适应窗口", "F"), "boxes": ("显示或隐藏标注框", "B"),
}


def shortcut_sequence(value):
    parts = [part.strip().lower() for part in str(value).split("+")]
    aliases = {"ctrl": "Control", "control": "Control", "shift": "Shift", "alt": "Alt"}
    keys = {"pgup": "Prior", "pageup": "Prior", "prior": "Prior",
            "pgdn": "Next", "pgdown": "Next", "pagedown": "Next", "next": "Next",
            "del": "Delete", "delete": "Delete", "esc": "Escape", "escape": "Escape",
            "return": "Return", "enter": "Return", "space": "space", "tab": "Tab",
            "backspace": "BackSpace", "insert": "Insert", "home": "Home", "end": "End",
            "left": "Left", "right": "Right", "up": "Up", "down": "Down"}
    modifiers = [aliases.get(part) for part in parts[:-1]]
    if None in modifiers or len(set(modifiers)) != len(modifiers):
        return None
    key = parts[-1]
    if key in keys:
        key = keys[key]
    elif re.fullmatch(r"f(?:[1-9]|1[0-9]|2[0-4])", key):
        key = key.upper()
    elif re.fullmatch(r"[a-z0-9]", key):
        key = key.upper() if "Shift" in modifiers else key
    else:
        return None
    ordered = [modifier for modifier in ("Control", "Alt", "Shift") if modifier in modifiers]
    return "<" + "-".join((*ordered, "KeyPress", key)) + ">"


@dataclass
class SidePanel:
    frame: tk.Frame
    title: str
    side: str
    default_width: int
    minimum: int
    width: int
    state: str
    protocol: str
    float_button: ctk.CTkButton


class DockWorkspace(tk.PanedWindow):
    """Resize side panes by dragging a sash, or float them using the title bar."""

    _CENTER_MIN = 148

    def __init__(self, parent, host, layout_key):
        scale = ctk.ScalingTracker.get_widget_scaling(parent)
        super().__init__(parent, orient="horizontal", bg=color("base"), bd=0, sashwidth=round(10 * scale), sashpad=0,
                         sashrelief="flat", showhandle=False, opaqueresize=True)
        self.host, self.layout_key = host, layout_key
        self.panels = {}
        self._widths_before_drag = {}
        self.center = tk.Frame(self, bg=color("base"), width=1, height=1)
        self.add(self.center, stretch="always", minsize=round(self._CENTER_MIN * scale))
        self.bind("<Map>", self._map)
        self.bind("<Unmap>", self._unmap)
        self.bind("<Configure>", self._fit_docked_panels)
        self.bind("<ButtonPress-1>", self._begin_resize, add="+")
        self.bind("<ButtonRelease-1>", self._store_widths, add="+")

    def add_side(self, name, title, side, width, *, minimum=183):
        panel_frame = tk.Frame(self, bg=color("panel"), width=width, highlightthickness=1,
                               highlightbackground=color("line"), highlightcolor=color("line"))
        header = frame(panel_frame, fg_color=COLORS["panel"], cursor="fleur")
        header.pack(fill="x", padx=8, pady=(7, 4))
        title_label = label(header, title, kind="section", anchor="w", cursor="fleur")
        title_label.pack(side="left", fill="x", expand=True, padx=(5, 0))
        controls = (
            button(header, "↗", lambda: self._toggle_float(name), kind="flat", width=30, height=28),
            button(header, "×", lambda: self.set_panel(name, "hidden"), kind="flat", width=30, height=28),
        )
        for control in reversed(controls):
            control.pack(side="right")
        for widget in (header, title_label):
            widget.bind("<ButtonPress-1>", lambda event: self._arm_drag(event, name))
            widget.bind("<B1-Motion>", lambda event: self._drag_panel(event, name))
        frame(panel_frame, fg_color=COLORS["line"], height=1).pack(fill="x", padx=11, pady=(0, 7))
        content = frame(panel_frame, fg_color=COLORS["panel"], width=1, height=1)
        content.pack(fill="both", expand=True, padx=9, pady=(0, 9))
        saved = self.host.settings.get(self.layout_key, {})
        saved = saved.get(name, {}) if isinstance(saved, dict) else {}
        saved = saved if isinstance(saved, dict) else {}
        try:
            if "logical_width" in saved:
                measured = int(saved["logical_width"])
            elif "width" in saved and self.layout_key not in ("batch_layout", "split_layout"):
                scale = ctk.ScalingTracker.get_widget_scaling(self.master)
                measured = round(int(saved["width"]) / scale)
            else:
                measured = width
        except (ValueError, TypeError):
            measured = width
        measured = min(max(measured, minimum), 700)
        protocol = self.register(lambda: self.set_panel(name, "hidden"))
        self.panels[name] = SidePanel(panel_frame, title, side, width, minimum, measured, "", protocol, controls[0])
        state = saved.get("state")
        self.set_panel(name, state if state in ("hidden", "floating") else "docked", persist=False)
        return content

    def _fit_docked_panels(self, _event=None):
        docked = [panel for panel in self.panels.values() if panel.state == "docked"]
        scale = ctk.ScalingTracker.get_widget_scaling(self.master)
        sash_width = round(10 * scale)
        center_minimum = round(self._CENTER_MIN * scale)
        if int(self.cget("sashwidth")) != sash_width:
            self.configure(sashwidth=sash_width)
            self.paneconfigure(self.center, minsize=center_minimum)
        available = (self.winfo_width() - center_minimum - len(docked) * sash_width) / scale
        minimum = sum(panel.minimum for panel in docked)
        flexible = sum(panel.width for panel in docked) - minimum
        portion = max(0, min(1, (available - minimum) / flexible)) if flexible else 1
        for panel in docked:
            width = round((panel.minimum + (panel.width - panel.minimum) * portion) * scale)
            minimum_width = round(panel.minimum * scale)
            if int(self.panecget(panel.frame, "width")) != width or int(self.panecget(panel.frame, "minsize")) != minimum_width:
                self.paneconfigure(panel.frame, width=width, minsize=minimum_width)

    def _arm_drag(self, event, name):
        self._drag_start = name, event.x_root, event.y_root

    def _drag_panel(self, event, name):
        if self.panels[name].state != "docked" or not hasattr(self, "_drag_start"):
            return
        origin, x, y = self._drag_start
        if origin == name and (abs(event.x_root - x) > 12 or abs(event.y_root - y) > 12):
            self.set_panel(name, "floating", position=(event.x_root - 60, event.y_root - 20))

    def _toggle_float(self, name):
        state = self.panels[name].state
        self.set_panel(name, "docked" if state == "floating" else "floating")

    def _wm(self, command, panel, *args):
        return self.tk.call("wm", command, panel.frame, *args)

    def set_panel(self, name, state, *, position=None, persist=True):
        panel = self.panels[name]
        if panel.state == state:
            return
        if panel.state == "docked":
            self.forget(panel.frame)
        elif panel.state == "floating":
            self._wm("forget", panel)
        panel.state = state
        panel.float_button.configure(text="↙" if state == "floating" else "↗")
        scale = ctk.ScalingTracker.get_widget_scaling(self.master)
        if state == "docked":
            relative = {"before" if panel.side == "left" else "after": self.center}
            self.add(panel.frame, stretch="never", minsize=round(panel.minimum * scale),
                     width=round(panel.width * scale), **relative)
        elif state == "floating":
            self._wm("manage", panel)
            self._wm("withdraw", panel)
            self._wm("title", panel, f"框镜 · {panel.title}")
            self._wm("minsize", panel, round(panel.minimum * scale), round(320 * scale))
            self._wm("protocol", panel, "WM_DELETE_WINDOW", panel.protocol)
            x, y = position or (self.winfo_rootx() + 28, self.winfo_rooty() + 36)
            size = f"{round(max(255, panel.width) * scale)}x{round(490 * scale)}"
            self._wm("geometry", panel, f"{size}+{max(0, x)}+{max(0, y)}")
            if self.winfo_ismapped():
                self._wm("deiconify", panel)
        if persist:
            self._fit_docked_panels()
            self._persist()

    def _begin_resize(self, event):
        if self.identify(event.x, event.y):
            self._widths_before_drag = {name: panel.frame.winfo_width() for name, panel in self.panels.items()
                                        if panel.state == "docked"}

    def _store_widths(self, _event):
        changed = False
        before, self._widths_before_drag = self._widths_before_drag, {}
        scale = ctk.ScalingTracker.get_widget_scaling(self.master)
        for name, original in before.items():
            panel = self.panels[name]
            actual = panel.frame.winfo_width()
            width = round(actual / scale)
            if panel.state == "docked" and actual != original and width >= panel.minimum and panel.width != width:
                panel.width = width
                changed = True
        if changed:
            self._persist()

    def _persist(self):
        self.host.settings[self.layout_key] = {name: {"state": panel.state, "logical_width": panel.width}
                                               for name, panel in self.panels.items()}
        if hasattr(self.host, "save_settings"):
            self.host.save_settings()

    def _map(self, event):
        if event.widget is self:
            for panel in self.panels.values():
                if panel.state == "floating":
                    self._wm("deiconify", panel)
            self._fit_docked_panels()

    def _unmap(self, event):
        if event.widget is self:
            for panel in self.panels.values():
                if panel.state == "floating":
                    self._wm("withdraw", panel)

    def menu(self, anchor):
        menu = tk.Menu(self, tearoff=False, background=color("panel"), foreground=color("text"),
                       activebackground=color("selected"), activeforeground=color("text"))
        for name, panel in self.panels.items():
            if panel.state != "docked":
                menu.add_command(label=f"停靠{panel.title}", command=lambda name=name: self.set_panel(name, "docked"))
            if panel.state != "floating":
                menu.add_command(label=f"浮动{panel.title}", command=lambda name=name: self.set_panel(name, "floating"))
            if panel.state != "hidden":
                menu.add_command(label=f"隐藏{panel.title}", command=lambda name=name: self.set_panel(name, "hidden"))
            menu.add_separator()
        menu.add_command(label="恢复默认布局", command=self.reset)
        try:
            menu.tk_popup(anchor.winfo_rootx(), anchor.winfo_rooty() + anchor.winfo_height())
        finally:
            menu.grab_release()
            menu.destroy()

    def reset(self):
        for name, panel in self.panels.items():
            self.set_panel(name, "docked", persist=False)
            panel.width = panel.default_width
        self._fit_docked_panels()
        self._persist()

    def apply_preferences(self):
        self.configure(bg=color("base"))
        self.center.configure(bg=color("base"))
        for panel in self.panels.values():
            panel.frame.configure(bg=color("panel"), highlightbackground=color("line"), highlightcolor=color("line"))


class AnnotationPage(Page):
    def __init__(self, parent, host):
        super().__init__(parent, "手工标注")
        self.host = host
        self.dataset = self.current_sample = None
        self.boxes = self.shown_samples = ()
        self.visible_keys = {}
        self._sample_index = {}
        self.undo_history = []
        self.dirty = False
        self._updating_filters = False
        self._filter_id = None
        self._bindings = set()
        self._shortcut_tag = f"BoxLensAnnotation{str(self)}"

        self.save_button = button(self.header, "保存标注", self.save, kind="primary", width=96)
        self.save_button.pack(side="right")
        self.next_button = button(self.header, "下一张 →", self._step_next, width=80)
        self.next_button.pack(side="right", padx=(4, 8))
        self.previous_button = button(self.header, "← 上一张", self._step_previous, width=80)
        self.previous_button.pack(side="right")
        panels = button(self.header, "面板 ▾", lambda: self.workspace.menu(panels), kind="flat", width=67)
        panels.pack(side="right", padx=(0, 5))
        self.return_button = button(self.header, "返回评估", None, kind="flat", width=77)

        bar = card(self.body)
        bar.pack(fill="x", pady=(0, 11))
        label(bar, "工具", kind="field").pack(side="left", padx=(13, 8))
        self.mode = segmented(bar, ("选择", "矩形框"), self._draw_mode)
        self.mode.set("选择")
        self.mode.pack(side="left", pady=8)
        label(bar, "新框类别", kind="field").pack(side="left", padx=(14, 8))
        self.draw_class = combo(bar, ("无类别",), width=126, command=self._draw_mode)
        self.draw_class.pack(side="left")
        self.fit_button = button(bar, "适应画布", self._fit, kind="flat", width=75)
        self.fit_button.pack(side="right", padx=(1, 8))
        self.undo_button = button(bar, "撤销", self.undo, kind="flat", width=53)
        self.undo_button.pack(side="right")
        self.show_boxes = tk.BooleanVar(master=self, value=True)
        check(bar, "显示标注", variable=self.show_boxes, command=self._visibility,
              width=88).pack(side="right", padx=(6, 3))

        self.workspace = DockWorkspace(self.body, host, "annotation_layout")
        self.workspace.pack(fill="both", expand=True)
        stage = card(self.workspace.center)
        stage.pack(fill="both", expand=True)
        self.status = label(stage, "画布", kind="caption", anchor="w", width=1)
        self.status.pack(fill="x", padx=10, pady=(6, 5))
        self.canvas = Canvas(stage, on_selected=self._box_selected, on_changed=self._record_boxes)
        self.canvas.pack(fill="both", expand=True, padx=5, pady=(0, 5))
        self._sample_panel(self.workspace.add_side("samples", "图片样本", "left", 219))
        self._property_panel(self.workspace.add_side("properties", "标注属性", "right", 217))
        self._tag_widgets(self)
        self.apply_preferences()
        self._filter()

    def _sample_panel(self, parent):
        label(parent, "搜索图片路径", kind="field", anchor="w").pack(fill="x", pady=(0, 2))
        self.search_value = tk.StringVar(master=self)
        self.search_value.trace_add("write", self._schedule_filter)
        self.search = entry(parent, textvariable=self.search_value, placeholder_text="搜索图片路径", width=1)
        self.search.pack(fill="x", pady=(0, 6))
        self.filter_split = combo(parent, ("所有划分", *SPLIT_NAMES.values()), command=self._filter, width=1)
        self.filter_class = combo(parent, ("所有类别",), command=self._filter, width=1)
        self.state_labels = {**LABEL_NAMES, "negative": "已确认负样本", "issues": "有质检问题"}
        self.filter_state = combo(parent, ("所有状态", *self.state_labels.values()), command=self._filter, width=1)
        self._reset_filters()
        for control in (self.filter_split, self.filter_state, self.filter_class):
            control.pack(fill="x", pady=(0, 5))
        self.count = label(parent, "", kind="caption", anchor="w")
        self.count.pack(side="bottom", fill="x", padx=4, pady=(4, 0))
        self.samples = Table(parent, ("图片", "状态"), (104, 68), empty="暂无图片")
        self.samples.pack(fill="both", expand=True)
        self.samples.tree.bind("<<TreeviewSelect>>", self._sample_selected)

    def _property_panel(self, parent):
        parent.grid_columnconfigure(0, weight=1)
        parent.grid_rowconfigure(0, weight=1)
        self.box_table = Table(parent, ("类别", "编号"), (108, 48), height=4, empty="暂无标注框")
        self.box_table.grid(row=0, column=0, sticky="nsew")
        self.box_table.tree.bind("<<TreeviewSelect>>", self._table_selected)
        self.edit_class = combo(parent, ("无类别",), command=self._change_class, width=1)
        self.edit_class.grid(row=1, column=0, sticky="ew", pady=(6, 0))
        self.coordinates = label(parent, "", kind="caption", anchor="w", justify="left")
        self.coordinates.grid(row=2, column=0, sticky="ew", padx=4)
        self.delete_button = button(parent, "删除选中框", self._delete, kind="danger")
        self.delete_button.grid(row=3, column=0, sticky="ew", pady=(0, 3))
        self.negative_button = button(parent, "确认为负样本", self._toggle_negative)
        self.negative_button.grid(row=4, column=0, sticky="ew")
        label(parent, "质检问题", kind="caption", anchor="w").grid(row=5, column=0, sticky="ew", padx=3, pady=(6, 0))
        self.issues = ctk.CTkTextbox(parent, width=1, height=58, fg_color=COLORS["subtle"],
                                     text_color=COLORS["text"], corner_radius=6, wrap="word", state="disabled")
        self.issues.grid(row=6, column=0, sticky="ew")

    def _tag_widgets(self, widget):
        tags = widget.bindtags()
        widget.bindtags((tags[0], self._shortcut_tag, *tags[1:]))
        for child in widget.winfo_children():
            self._tag_widgets(child)

    def apply_preferences(self):
        self.canvas.apply_preferences(self.host.settings)
        self.workspace.apply_preferences()
        self.issues.tag_config("selected_issue", background=color("selected"))
        triggers = {
            "save": self.save, "undo": self.undo, "previous": self._step_previous, "next": self._step_next,
            "draw": self._toggle_draw, "delete": self._delete, "fit": self._fit, "boxes": self._toggle_boxes,
        }
        for sequence in self._bindings:
            self.unbind_class(self._shortcut_tag, sequence)
        self._bindings.clear()
        configured = self.host.settings.get("shortcuts", {})
        for key, (_, default) in SHORTCUTS.items():
            sequence = shortcut_sequence(configured.get(key, default))
            if not sequence or sequence in self._bindings:
                continue
            action = triggers[key]
            modified = any(modifier in sequence for modifier in ("Control", "Alt"))

            def trigger(event, callback=action, modified=modified):
                if not modified and (event.state & (0x4 | 0x20000)
                                     or isinstance(event.widget, (tk.Entry, tk.Text, ttk.Entry))):
                    return
                if not getattr(self.host, "busy", False):
                    callback()
                    return "break"

            self.bind_class(self._shortcut_tag, sequence, trigger)
            self._bindings.add(sequence)

    def reset_layout(self):
        self.workspace.reset()

    def _reset_filters(self):
        self._updating_filters = True
        self.search_value.set("")
        self.filter_split.set("所有划分")
        self.filter_class.set("所有类别")
        self.filter_state.set("所有状态")
        self._updating_filters = False

    def set_dataset(self, dataset, focus_key=None):
        source_changed = self.dataset is None or self.dataset.source != dataset.source
        keep_class = self.filter_class.get()
        if source_changed:
            self._reset_filters()
        previous = self.current_sample.key if self.current_sample and not source_changed else None
        self.dataset = dataset
        self._sample_index = {sample.key: sample for sample in dataset.samples}
        self.class_choices = tuple(f"{index} · {name}" for index, name in enumerate(dataset.classes))
        self.class_ids = {name: index for index, name in enumerate(self.class_choices)}
        self.filter_class.configure(values=["所有类别", *self.class_choices])
        self.filter_class.set(keep_class if not source_changed and keep_class in self.class_ids else "所有类别")
        for control in (self.draw_class, self.edit_class):
            control.configure(values=list(self.class_choices) or ["无类别"])
            if source_changed or control.get() not in self.class_ids:
                control.set(self.class_choices[0] if self.class_choices else "无类别")
        self.dirty = False
        self._filter(preferred=focus_key or previous, force=True)

    def _schedule_filter(self, *_args):
        if not self._updating_filters:
            if self._filter_id is not None:
                self.after_cancel(self._filter_id)
            self._filter_id = self.after(130, self._filter)

    def _filter(self, *_args, preferred=None, force=False):
        if self._filter_id is not None:
            self.after_cancel(self._filter_id)
            self._filter_id = None
        split = next((key for key, title in SPLIT_NAMES.items() if title == self.filter_split.get()), None)
        state = next((key for key, title in self.state_labels.items() if title == self.filter_state.get()), None)
        class_id = getattr(self, "class_ids", {}).get(self.filter_class.get())
        query = self.search_value.get().strip().casefold()
        self.shown_samples = tuple(
            sample for sample in self._sample_index.values()
            if (split is None or split == sample.split)
            and (state is None or state == sample.label_state
                 or (state == "negative" and sample.negative) or (state == "issues" and sample.issues))
            and (class_id is None or any(box.class_id == class_id for box in sample.boxes))
            and query in sample.key.casefold()
        )
        self.visible_keys = {sample.key: index for index, sample in enumerate(self.shown_samples)}
        if force and preferred in self._sample_index and preferred not in self.visible_keys:
            self._reset_filters()
            self._filter(preferred=preferred, force=True)
            return
        self.samples.set_rows(
            ((sample.key, "负样本" if sample.negative else LABEL_NAMES[sample.label_state])
             for sample in self.shown_samples), self.visible_keys,
        )
        self.count.configure(text=f"{len(self.shown_samples):,} 张图片")
        current = self.current_sample.key if self.current_sample else None
        index = self.visible_keys.get(preferred or current)
        if not self.dirty:
            chosen = self.shown_samples[index or 0] if self.shown_samples else None
            if force or chosen is not self.current_sample:
                self._load(chosen)
            if chosen:
                self.samples.select(chosen.key)
        elif index is not None:
            self.samples.select(current)
        self._buttons()

    def _sample_selected(self, _event):
        keys = self.samples.selected_keys()
        if keys and keys[0] in self._sample_index:
            self._choose(self._sample_index[keys[0]])

    def focus_sample(self, key, line=None):
        sample = self._sample_index.get(key)
        if sample is None or not self._choose(sample):
            return False
        if key not in self.visible_keys:
            self._reset_filters()
            self._filter(preferred=key)
        if line is not None:
            first = self.issues.search(f"第 {line} 行", "1.0", stopindex="end")
            if first:
                self.issues.tag_remove("selected_issue", "1.0", "end")
                self.issues.tag_add("selected_issue", first, f"{first} lineend")
                self.issues.see(first)
        return True

    def _choose(self, sample):
        if sample is self.current_sample:
            return True
        if getattr(self.host, "busy", False):
            self._restore_selected_sample()
            return False
        if self.dirty:
            answer = messagebox.askyesnocancel(
                "未保存的标注", "当前图片有未保存的修改。切换图片前是否保存？",
                parent=self.winfo_toplevel(),
            )
            if answer is not False:
                self._restore_selected_sample()
                if answer is True:
                    self.save(focus_key=sample.key)
                return False
        self._load(sample)
        self.samples.select(sample.key)
        return True

    def _restore_selected_sample(self):
        if self.current_sample and self.current_sample.key in self.visible_keys:
            self.samples.select(self.current_sample.key)
        else:
            self.samples.tree.selection_remove(self.samples.tree.selection())

    def _step_previous(self):
        self._step(-1)

    def _step_next(self):
        self._step(1)

    def _step(self, direction):
        key = self.current_sample.key if self.current_sample is not None else None
        index = self.visible_keys.get(key, -1) + direction
        if 0 <= index < len(self.shown_samples):
            self._choose(self.shown_samples[index])

    def discard_if_confirmed(self):
        if not self.dirty:
            return True
        if not messagebox.askokcancel("未保存的标注", "放弃当前未保存的标注修改？",
                                      default="cancel", parent=self.winfo_toplevel()):
            return False
        self._load(self.current_sample)
        return True

    def _load(self, sample):
        self.current_sample = sample
        self.dirty = False
        self.undo_history.clear()
        self.canvas.set_image(sample.image_path if sample and sample.image_size else None,
                              self.dataset.classes if self.dataset else ())
        self.canvas.set_empty_message(
            "无法读取此图片。" if sample else
            "当前筛选下没有图片。" if self.dataset else "打开数据集后可查看和绘制标注。"
        )
        self.mode.set("选择")
        self.canvas.set_draw_class(None)
        self._display_boxes(sample.boxes if sample else ())
        description = [
            f"第 {issue.line} 行 · {issue.message}" if issue.line is not None else
            f"{ISSUE_NAMES.get(issue.code, issue.code)} · {issue.message}"
            for issue in (sample.issues if sample else ())
        ]
        self.issues.configure(state="normal")
        self.issues.delete("1.0", "end")
        self.issues.insert("1.0", "\n".join(description) if description else "无质检问题" if sample else "")
        self.issues.configure(state="disabled")
        self._buttons()

    def _editable(self):
        return bool(self.canvas.has_image and self.current_sample and not any(
            issue.code in ("pair_collision", "read_only_label") for issue in self.current_sample.issues
        ))

    def _buttons(self):
        sample = self.current_sample
        editable = self._editable()
        can_draw = editable and bool(self.dataset.classes)
        position = self.visible_keys.get(sample.key, -1) if sample else -1
        self.canvas.read_only = not editable
        for control, enabled in (
            (self.previous_button, position > 0), (self.next_button, position + 1 < len(self.visible_keys)),
            (self.fit_button, self.canvas.has_image), (self.mode, can_draw),
            (self.undo_button, bool(self.undo_history)),
            (self.save_button, editable and (self.dirty or sample.label_state == "invalid")),
            (self.negative_button, self.canvas.has_image and sample and sample.label_state in ("empty", "missing")
             and not self.dirty and all(issue.code != "pair_collision" for issue in sample.issues)),
        ):
            control.configure(state="normal" if enabled else "disabled")
        self.draw_class.configure(state="readonly" if can_draw else "disabled")
        self.negative_button.configure(text="取消负样本确认" if sample and sample.negative else "确认为负样本")
        if sample:
            dimensions = " × ".join(map(str, sample.image_size)) if sample.image_size else "无法读取"
            dirty = "  ·  未保存" if self.dirty else ""
            self.status.configure(text=f"{sample.key}  ·  {dimensions}  ·  {len(self.boxes)} 个框{dirty}")
        else:
            self.status.configure(text="画布")

    def _display_boxes(self, boxes):
        self.boxes = tuple(boxes)
        self.canvas.set_boxes(self.boxes)
        self.box_table.set_rows((Canvas._class_name(self.dataset.classes, box.class_id), index + 1)
                                for index, box in enumerate(self.boxes))
        self._box_selected(self.canvas.selected)

    def _record_boxes(self, boxes):
        boxes = tuple(boxes)
        if boxes != self.boxes:
            self.undo_history.append(self.boxes)
            self._display_boxes(boxes)
            self.dirty = boxes != self.current_sample.boxes
            self._buttons()

    def _draw_mode(self, _value=None):
        enabled = self.mode.get() == "矩形框" and self._editable()
        if enabled:
            self.show_boxes.set(True)
            self._visibility()
        self.canvas.set_draw_class(getattr(self, "class_ids", {}).get(self.draw_class.get()) if enabled else None)

    def _toggle_draw(self):
        if self.mode.cget("state") != "disabled":
            self.mode.set("选择" if self.mode.get() == "矩形框" else "矩形框")
            self._draw_mode()

    def _fit(self):
        self.canvas.fit()

    def _visibility(self):
        self.canvas.set_boxes_visible(self.show_boxes.get())

    def _toggle_boxes(self):
        self.show_boxes.set(not self.show_boxes.get())
        self._visibility()

    def _table_selected(self, _event):
        keys = self.box_table.selected_keys()
        if keys:
            self.canvas.select(keys[0])

    def _box_selected(self, index):
        valid = 0 <= index < len(self.boxes)
        if valid:
            box = self.boxes[index]
            self.box_table.select(index)
            name = self.class_choices[box.class_id]
            self.edit_class.set(name)
            self.coordinates.configure(text=f"中心 {box.cx:.3f}, {box.cy:.3f}\n宽高 {box.width:.3f}, {box.height:.3f}")
        else:
            self.box_table.tree.selection_remove(self.box_table.tree.selection())
            self.coordinates.configure(text="选择检测框查看坐标。")
        editable = valid and self._editable()
        self.edit_class.configure(state="readonly" if editable else "disabled")
        self.delete_button.configure(state="normal" if editable else "disabled")

    def _change_class(self, value):
        index = self.canvas.selected
        class_id = self.class_ids.get(value)
        if not getattr(self.host, "busy", False) and class_id is not None and index >= 0 and self._editable():
            boxes = list(self.boxes)
            boxes[index] = replace(boxes[index], class_id=class_id)
            self._record_boxes(boxes)

    def _delete(self):
        index = self.canvas.selected
        if not getattr(self.host, "busy", False) and index >= 0 and self._editable():
            self.canvas.select(-1)
            self._record_boxes(self.boxes[:index] + self.boxes[index + 1:])

    def _toggle_negative(self):
        if not getattr(self.host, "busy", False) and self.negative_button.cget("state") != "disabled":
            self.host.review_negative(self.current_sample, not self.current_sample.negative)

    def undo(self):
        if self.undo_history:
            self._display_boxes(self.undo_history.pop())
            self.dirty = self.boxes != self.current_sample.boxes
            self._buttons()

    def save(self, *, focus_key=None):
        if getattr(self.host, "busy", False) or self.save_button.cget("state") == "disabled":
            return False
        invalid = self.current_sample.label_state == "invalid"
        if invalid and not messagebox.askokcancel(
            "修复异常标签", "保存将用画布上的检测框重写标签文件，并移除无法解析的行。",
            default="cancel", parent=self.winfo_toplevel(),
        ):
            return False
        return self.host.save_annotation(self.current_sample, self.boxes, invalid, focus_key=focus_key)

    def destroy(self):
        if self._filter_id is not None:
            self.after_cancel(self._filter_id)
        for sequence in self._bindings:
            self.unbind_class(self._shortcut_tag, sequence)
        super().destroy()
