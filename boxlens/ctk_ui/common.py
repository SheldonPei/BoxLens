"""BoxLens desktop surfaces, controls, and tables."""

from __future__ import annotations

import math
import os
import subprocess
import sys
import tkinter as tk
from tkinter import ttk

import customtkinter as ctk


COLORS = {
    "base": ("#f3f5f8", "#161a20"),
    "panel": ("#ffffff", "#1e242d"),
    "subtle": ("#edf1f6", "#272f3b"),
    "line": ("#dbe2ea", "#364150"),
    "text": ("#182335", "#eff4fc"),
    "muted": ("#546478", "#aab8c9"),
    "primary": ("#005fb8", "#60cdff"),
    "on_primary": ("#ffffff", "#092235"),
    "hover_primary": ("#004f9a", "#84daff"),
    "selected": ("#dcebf9", "#263e57"),
    "danger": ("#b42325", "#ff9ba6"),
    "canvas": ("#e8eef5", "#141b24"),
    "canvas_grid": ("#d5dfeb", "#263448"),
}

PAGE_INSET = 26

SPLIT_NAMES = {"": "未划分", "train": "训练集", "val": "验证集", "test": "测试集"}
LABEL_NAMES = {"valid": "有标注", "missing": "标签缺失", "empty": "空标签", "invalid": "标签异常"}
ISSUE_NAMES = {
    "missing_label": "标签缺失", "empty_label": "空标签", "invalid_row": "标注行格式异常",
    "invalid_class": "类别无效", "invalid_coordinates": "坐标无效", "duplicate_box": "重复框",
    "orphan_label": "孤立标签", "broken_image": "图片无法读取", "duplicate_image": "重复图片",
    "pair_collision": "图像或标签路径冲突", "invalid_encoding": "标签编码异常",
    "label_read_error": "标签无法读取", "read_only_label": "标签只读", "split_conflict": "图片划分冲突",
}

FONT = "Microsoft YaHei UI"


def color(key):
    return COLORS[key][ctk.get_appearance_mode() == "Dark"]


def font(size=13, weight="normal"):
    return (FONT, size, weight)


def label(parent, text="", *, kind="body", **kwargs):
    size, weight = {
        "title": (28, "bold"), "section": (15, "bold"), "caption": (12, "normal"),
        "field": (12, "bold"), "metric": (29, "bold"),
    }.get(kind, (13, "normal"))
    kwargs.setdefault("font", font(size, weight))
    kwargs.setdefault("text_color", COLORS["muted" if kind in {"muted", "caption"} else "text"])
    kwargs.setdefault("height", size + 7)
    return ctk.CTkLabel(parent, text=text, **kwargs)


def frame(parent, **kwargs):
    kwargs.setdefault("fg_color", "transparent")
    kwargs.setdefault("corner_radius", 0)
    kwargs.setdefault("width", 1)
    kwargs.setdefault("height", 1)
    return ctk.CTkFrame(parent, **kwargs)


class Button(ctk.CTkButton):
    def __init__(self, parent, *, kind, **kwargs):
        self._kind = kind
        super().__init__(parent, **kwargs)
        self.configure(state=self.cget("state"))

    def configure(self, **kwargs):
        if "state" in kwargs and self._kind == "primary":
            enabled = kwargs["state"] != "disabled"
            kwargs.setdefault("fg_color", COLORS["primary" if enabled else "subtle"])
        super().configure(**kwargs)


def button(parent, text, command=None, *, kind="secondary", **kwargs):
    background, foreground, hover = {
        "primary": ("primary", "on_primary", "hover_primary"),
        "secondary": ("panel", "text", "subtle"),
        "flat": (None, "text", "subtle"),
        "danger": (None, "danger", "subtle"),
    }[kind]
    kwargs.setdefault("height", 34)
    kwargs.setdefault("corner_radius", 6)
    kwargs.setdefault("width", 84)
    kwargs.setdefault("font", font(13, "bold" if kind == "primary" else "normal"))
    kwargs.setdefault("fg_color", COLORS[background] if background else "transparent")
    kwargs.setdefault("text_color", COLORS[foreground])
    kwargs.setdefault("text_color_disabled", COLORS["muted"])
    kwargs.setdefault("hover_color", COLORS[hover])
    if kind == "secondary":
        kwargs.setdefault("border_width", 1)
        kwargs.setdefault("border_color", COLORS["line"])
    return Button(parent, kind=kind, text=text, command=command, **kwargs)


class Entry(ctk.CTkEntry):
    def __init__(self, parent, **kwargs):
        kwargs.setdefault("height", 34)
        kwargs.setdefault("font", font())
        kwargs.setdefault("corner_radius", 6)
        kwargs.setdefault("border_width", 1)
        kwargs.setdefault("border_color", COLORS["line"])
        kwargs.setdefault("text_color", COLORS["text"])
        kwargs.setdefault("placeholder_text_color", COLORS["muted"])
        kwargs.setdefault("fg_color", COLORS["panel"])
        super().__init__(parent, **kwargs)

    def _create_grid(self):
        super()._create_grid()
        # Center the native entry so it cannot cover the lower border at fractional DPI.
        self._entry.grid_configure(sticky="ew")


def entry(parent, **kwargs):
    return Entry(parent, **kwargs)


class ComboBox(ctk.CTkComboBox):
    def __init__(self, parent, values, *, variable=None, **kwargs):
        self.variable = variable if variable is not None else tk.StringVar(parent, value=values[0] if values else "")
        super().__init__(parent, values=values, variable=self.variable, **kwargs)

    def set(self, value):
        self.variable.set(value)


def combo(parent, values, **kwargs):
    kwargs.setdefault("height", 34)
    kwargs.setdefault("state", "readonly")
    kwargs.setdefault("font", font())
    kwargs.setdefault("dropdown_font", font())
    kwargs.setdefault("fg_color", COLORS["panel"])
    kwargs.setdefault("border_color", COLORS["line"])
    kwargs.setdefault("border_width", 1)
    kwargs.setdefault("corner_radius", 6)
    kwargs.setdefault("button_color", COLORS["line"])
    kwargs.setdefault("button_hover_color", COLORS["selected"])
    kwargs.setdefault("text_color", COLORS["text"])
    kwargs.setdefault("text_color_disabled", COLORS["muted"])
    kwargs.setdefault("dropdown_fg_color", COLORS["panel"])
    kwargs.setdefault("dropdown_text_color", COLORS["text"])
    kwargs.setdefault("dropdown_hover_color", COLORS["selected"])
    return ComboBox(parent, list(values), **kwargs)


def card(parent, **kwargs):
    kwargs.setdefault("fg_color", COLORS["panel"])
    kwargs.setdefault("corner_radius", 9)
    kwargs.setdefault("border_width", 1)
    kwargs.setdefault("border_color", COLORS["line"])
    return ctk.CTkFrame(parent, **kwargs)


def check(parent, text, **kwargs):
    kwargs.setdefault("font", font())
    kwargs.setdefault("fg_color", COLORS["primary"])
    kwargs.setdefault("hover_color", COLORS["hover_primary"])
    kwargs.setdefault("checkmark_color", COLORS["on_primary"])
    kwargs.setdefault("text_color", COLORS["text"])
    kwargs.setdefault("border_color", COLORS["muted"])
    kwargs.setdefault("height", 25)
    kwargs.setdefault("checkbox_width", 17)
    kwargs.setdefault("checkbox_height", 17)
    kwargs.setdefault("border_width", 1)
    kwargs.setdefault("corner_radius", 4)
    return ctk.CTkCheckBox(parent, text=text, **kwargs)


def segmented(parent, values, command=None):
    return ctk.CTkSegmentedButton(
        parent, values=list(values), command=command, height=34, corner_radius=7, border_width=3,
        fg_color=COLORS["subtle"], selected_color=COLORS["selected"], selected_hover_color=COLORS["selected"],
        unselected_color=COLORS["subtle"], unselected_hover_color=COLORS["line"],
        text_color=COLORS["text"], font=font(13, "bold"),
    )


class NumberEntry(Entry):
    """Plain editable number with range validation and optional keyboard steps."""

    def __init__(self, parent, value, *, minimum=None, maximum=None, step=1, decimals=None, **kwargs):
        self.minimum, self.maximum = minimum, maximum
        self.step, self.decimals = step, decimals
        self.variable = tk.StringVar(master=parent, value=self._format(value))
        super().__init__(parent, textvariable=self.variable, **kwargs)
        self.bind("<Up>", lambda event: self._nudge(1))
        self.bind("<Down>", lambda event: self._nudge(-1))

    def _format(self, value):
        return str(int(value)) if self.decimals is None else f"{value:.{self.decimals}f}"

    def value(self):
        try:
            raw = self.variable.get().strip()
            value = int(raw) if self.decimals is None else float(raw)
        except ValueError as error:
            raise ValueError("请输入有效数字。") from error
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError("请输入有效数字。")
        if self.minimum is not None and value < self.minimum:
            raise ValueError(f"数值不能小于 {self.minimum}。")
        if self.maximum is not None and value > self.maximum:
            raise ValueError(f"数值不能大于 {self.maximum}。")
        return value

    def _nudge(self, direction):
        try:
            value = self.value() + direction * self.step
        except ValueError:
            return "break"
        if self.minimum is not None:
            value = max(self.minimum, value)
        if self.maximum is not None:
            value = min(self.maximum, value)
        self.variable.set(self._format(value))
        return "break"


def configure_tables(root):
    style = ttk.Style(root)
    if style.theme_use() != "clam":
        style.theme_use("clam")
    scale = ctk.ScalingTracker.get_widget_scaling(root)
    style.configure("BoxLens.Treeview", background=color("panel"), fieldbackground=color("panel"),
                    foreground=color("text"), bordercolor=color("line"), lightcolor=color("panel"),
                    darkcolor=color("panel"), borderwidth=0, relief="flat", rowheight=round(29 * scale),
                    font=(FONT, -round(13 * scale)))
    style.configure("BoxLens.Treeview.Heading", background=color("subtle"), foreground=color("muted"),
                    borderwidth=0, relief="flat", padding=(round(8 * scale), round(6 * scale)),
                    font=(FONT, -round(12 * scale), "bold"))
    style.map("BoxLens.Treeview", background=[("selected", color("selected"))],
              foreground=[("selected", color("text"))])
    style.map("BoxLens.Treeview.Heading", background=[("active", color("subtle"))])


class Table(ctk.CTkFrame):
    def __init__(self, parent, headers, widths=None, *, multiple=False, height=8, empty=""):
        super().__init__(parent, width=1, height=1, fg_color=COLORS["panel"], corner_radius=7,
                         border_width=1, border_color=COLORS["line"])
        configure_tables(self)
        columns = tuple(str(index) for index in range(len(headers)))
        self.rowconfigure(0, weight=1)
        self.columnconfigure(0, weight=1)
        self.tree = ttk.Treeview(self, columns=columns, show="headings",
                                 selectmode="extended" if multiple else "browse", style="BoxLens.Treeview", height=height)
        self.tree.grid(row=0, column=0, sticky="nsew", padx=(1, 0), pady=(1, 1))
        yscroll = ctk.CTkScrollbar(self, command=self.tree.yview, fg_color=COLORS["panel"], width=10, height=1,
                                  button_color=COLORS["line"], button_hover_color=COLORS["muted"])
        yscroll.grid(row=0, column=1, sticky="ns", padx=(0, 1), pady=1)
        self.tree.configure(yscrollcommand=yscroll.set)
        xscroll = ctk.CTkScrollbar(self, command=self.tree.xview, orientation="horizontal", width=1, height=10,
                                  button_color=COLORS["line"], button_hover_color=COLORS["muted"])
        xscroll.grid(row=1, column=0, sticky="ew", padx=(1, 0), pady=(0, 1))

        def update_scrollbar(first, last):
            xscroll.set(first, last)
            if float(first) == 0 and float(last) == 1:
                xscroll.grid_remove()
            else:
                xscroll.grid()

        self.tree.configure(xscrollcommand=update_scrollbar)
        scale = self._get_widget_scaling()
        for index, (key, title) in enumerate(zip(columns, headers)):
            self.tree.heading(key, text=title, anchor="w")
            width = widths[index] if widths else (210 if index == 0 else 104)
            self.tree.column(key, width=round(width * scale), minwidth=round(40 * scale), stretch=index == 0, anchor="w")
        self.keys = {}
        self.empty = label(self, kind="caption", text_color=COLORS["muted"], fg_color=COLORS["panel"],
                           anchor="center", justify="center")
        self.set_empty(empty)

    def _set_scaling(self, widget_scaling, window_scaling):
        ratio = widget_scaling / self._get_widget_scaling()
        super()._set_scaling(widget_scaling, window_scaling)
        if hasattr(self, "tree") and ratio != 1:
            configure_tables(self)
            for key in self.tree["columns"]:
                width = round(self.tree.column(key, "width") * ratio)
                minimum = round(self.tree.column(key, "minwidth") * ratio)
                self.tree.column(key, width=width, minwidth=minimum)

    def set_empty(self, message):
        self.empty.configure(text=message)
        if message and not self.keys:
            self.empty.place(relx=.5, rely=.52, relwidth=.91, anchor="center")
        else:
            self.empty.place_forget()

    def set_rows(self, rows, keys=None):
        used = self.tree.get_children()
        if used:
            self.tree.delete(*used)
        self.keys.clear()
        values = enumerate(rows) if keys is None else zip(keys, rows)
        for index, (key, row) in enumerate(values):
            identifier = str(index)
            self.tree.insert("", "end", iid=identifier, values=tuple("" if cell is None else cell for cell in row))
            self.keys[identifier] = key
        self.set_empty(self.empty.cget("text"))

    def selected_keys(self):
        return [self.keys[iid] for iid in self.tree.selection() if iid in self.keys]

    def select(self, key):
        for iid, value in self.keys.items():
            if key == value:
                self.tree.selection_set(iid)
                self.tree.focus(iid)
                self.tree.see(iid)
                return


def dialog(parent, title, size):
    window = ctk.CTkToplevel(parent, fg_color=COLORS["base"])
    window.title(title)
    window.geometry(size)
    window.transient(parent.winfo_toplevel())
    return window


def open_local_path(path):
    if sys.platform == "win32":
        os.startfile(path)
    else:
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(path)])


def choose_files(parent, samples, selected=()):
    samples = tuple(samples)
    known = {sample.key for sample in samples}
    chosen = known.intersection(selected)
    visible = []
    result = None
    window = dialog(parent, "选择图片文件", "750x565")
    window.minsize(620, 420)
    page = Page(window, "选择图片文件")
    page.pack(fill="both", expand=True)
    actions = frame(page.body)
    actions.pack(fill="x", pady=(0, 9))
    bulk = frame(actions)
    bulk.pack(side="right", padx=(9, 0))
    search = entry(actions, width=1, placeholder_text="输入文件名或相对路径")
    search.pack(side="left", fill="x", expand=True)
    bottom = frame(page.body)
    bottom.pack(side="bottom", fill="x", pady=(9, 0))
    count = label(bottom, kind="caption")
    count.pack(side="left")
    selection_actions = frame(page.body)
    selection_actions.pack(side="bottom", fill="x", pady=(8, 0))
    listing = Table(page.body, ("选中 · 文件", "划分", "框数"), (330, 107, 70), multiple=True,
                    empty="没有匹配的图片")
    listing.pack(fill="both", expand=True)

    def refresh(*_):
        remembered = set(listing.selected_keys())
        query = search.get().strip().casefold()
        visible[:] = [sample for sample in samples if query in sample.key.casefold()]
        listing.set_rows(
            ((("✓   " if sample.key in chosen else "     ") + sample.key,
              SPLIT_NAMES.get(sample.split, sample.split), len(sample.boxes)) for sample in visible),
            (sample.key for sample in visible),
        )
        selection = [iid for iid, key in listing.keys.items() if key in remembered]
        if selection:
            listing.tree.selection_set(selection)
        count.configure(text=f"已选 {len(chosen):,} / {len(samples):,} 张")

    def mark(keys, select=True):
        if select:
            chosen.update(keys)
        else:
            chosen.difference_update(keys)
        refresh()
        return "break"

    def accept():
        nonlocal result
        result = tuple(sample.key for sample in samples if sample.key in chosen)
        window.destroy()

    for title, callback in (
        ("全选搜索结果", lambda: mark(sample.key for sample in visible)),
        ("全选全部", lambda: mark(known)),
        ("清空", lambda: mark(known, False)),
    ):
        button(bulk, title, callback, width=64).pack(side="left", padx=(6, 0))
    button(selection_actions, "取消勾选高亮行", lambda: mark(listing.selected_keys(), False)).pack(side="right")
    button(selection_actions, "勾选高亮行", lambda: mark(listing.selected_keys())).pack(side="right", padx=(0, 6))
    label(selection_actions, "Ctrl 多选 · Shift 连选 · 空格切换", kind="caption").pack(side="left")
    button(bottom, "应用选择", accept, kind="primary").pack(side="right")
    button(bottom, "取消", window.destroy, kind="flat").pack(side="right", padx=6)
    search.bind("<KeyRelease>", refresh)
    listing.tree.bind("<Control-a>", lambda event: mark(sample.key for sample in visible))
    listing.tree.bind("<space>", lambda event: mark(listing.selected_keys(), any(key not in chosen for key in listing.selected_keys())))
    listing.tree.bind("<Double-Button-1>", lambda event: mark(listing.selected_keys(), any(key not in chosen for key in listing.selected_keys())))
    window.bind("<Escape>", lambda event: window.destroy())
    refresh()
    window.update_idletasks()
    window.grab_set()
    search.focus_set()
    window.wait_window()
    return result


class Page(ctk.CTkFrame):
    def __init__(self, parent, title, description=""):
        super().__init__(parent, fg_color=COLORS["base"], corner_radius=0)
        heading = frame(self)
        heading.pack(fill="x", padx=PAGE_INSET, pady=(19, 16))
        self.header = frame(heading)
        self.header.pack(side="right", padx=(12, 0))
        titles = frame(heading)
        titles.pack(side="left", fill="x", expand=True)
        label(titles, title, kind="title", anchor="w").pack(anchor="w")
        if description:
            label(titles, description, kind="muted", anchor="w").pack(anchor="w", pady=(2, 0))
        self.body = frame(self)
        self.body.pack(fill="both", expand=True, padx=PAGE_INSET, pady=(0, 18))
