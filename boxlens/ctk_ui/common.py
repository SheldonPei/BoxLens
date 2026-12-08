"""Shared controls, colors, tables, and multi-file selection."""

from __future__ import annotations

import math
import tkinter as tk
from tkinter import ttk

import customtkinter as ctk


COLORS = {
    "base": ("#f3f5f8", "#161a20"), "panel": ("#ffffff", "#1e242d"),
    "subtle": ("#edf1f6", "#272f3b"), "line": ("#dbe2ea", "#364150"),
    "text": ("#182335", "#eff4fc"), "muted": ("#546478", "#aab8c9"),
    "primary": ("#005fb8", "#60cdff"), "on_primary": ("#ffffff", "#092235"),
    "hover_primary": ("#004f9a", "#84daff"), "selected": ("#dcebf9", "#263e57"),
    "danger": ("#b42325", "#ff9ba6"), "success": ("#10734a", "#7ce4ac"),
}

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
    size, weight = {"title": (27, "bold"), "section": (16, "bold"), "caption": (11, "normal")}.get(kind, (13, "normal"))
    kwargs.setdefault("font", font(size, weight))
    kwargs.setdefault("text_color", COLORS["muted" if kind in {"muted", "caption"} else "text"])
    return ctk.CTkLabel(parent, text=text, **kwargs)


def button(parent, text, command=None, *, kind="secondary", **kwargs):
    background, foreground, hover = {
        "primary": ("primary", "on_primary", "hover_primary"),
        "secondary": ("subtle", "text", "selected"),
        "flat": (None, "text", "subtle"),
        "danger": (None, "danger", "subtle"),
    }[kind]
    kwargs.setdefault("height", 34)
    kwargs.setdefault("corner_radius", 7)
    kwargs.setdefault("width", 84)
    kwargs.setdefault("font", font(13, "bold" if kind == "primary" else "normal"))
    kwargs.setdefault("fg_color", COLORS[background] if background else "transparent")
    kwargs.setdefault("text_color", COLORS[foreground])
    kwargs.setdefault("text_color_disabled", COLORS["on_primary" if kind == "primary" else "muted"])
    kwargs.setdefault("hover_color", COLORS[hover])
    return ctk.CTkButton(parent, text=text, command=command, **kwargs)


def entry(parent, **kwargs):
    kwargs.setdefault("height", 35)
    kwargs.setdefault("font", font())
    kwargs.setdefault("corner_radius", 7)
    kwargs.setdefault("border_width", 1)
    kwargs.setdefault("border_color", COLORS["line"])
    kwargs.setdefault("text_color", COLORS["text"])
    kwargs.setdefault("fg_color", COLORS["panel"])
    return ctk.CTkEntry(parent, **kwargs)


def combo(parent, values, **kwargs):
    kwargs.setdefault("height", 35)
    kwargs.setdefault("state", "readonly")
    kwargs.setdefault("font", font())
    kwargs.setdefault("dropdown_font", font())
    kwargs.setdefault("fg_color", COLORS["panel"])
    kwargs.setdefault("border_color", COLORS["line"])
    kwargs.setdefault("border_width", 1)
    kwargs.setdefault("button_color", COLORS["subtle"])
    kwargs.setdefault("button_hover_color", COLORS["selected"])
    kwargs.setdefault("text_color", COLORS["text"])
    kwargs.setdefault("dropdown_fg_color", COLORS["panel"])
    kwargs.setdefault("dropdown_text_color", COLORS["text"])
    kwargs.setdefault("dropdown_hover_color", COLORS["selected"])
    return ctk.CTkComboBox(parent, values=list(values), **kwargs)


def card(parent, **kwargs):
    kwargs.setdefault("fg_color", COLORS["panel"])
    kwargs.setdefault("corner_radius", 11)
    return ctk.CTkFrame(parent, **kwargs)


def check(parent, text, **kwargs):
    kwargs.setdefault("font", font())
    kwargs.setdefault("fg_color", COLORS["primary"])
    kwargs.setdefault("hover_color", COLORS["hover_primary"])
    kwargs.setdefault("checkmark_color", COLORS["on_primary"])
    kwargs.setdefault("text_color", COLORS["text"])
    kwargs.setdefault("border_color", COLORS["muted"])
    return ctk.CTkCheckBox(parent, text=text, **kwargs)


class NumberEntry(ctk.CTkEntry):
    """Plain editable number with range validation and optional keyboard steps."""

    def __init__(self, parent, value, *, minimum=None, maximum=None, step=1, decimals=None, **kwargs):
        self.minimum, self.maximum = minimum, maximum
        self.step, self.decimals = step, decimals
        self.variable = tk.StringVar(master=parent, value=self._format(value))
        kwargs.setdefault("height", 35)
        kwargs.setdefault("font", font())
        kwargs.setdefault("corner_radius", 7)
        kwargs.setdefault("border_width", 1)
        kwargs.setdefault("border_color", COLORS["line"])
        kwargs.setdefault("fg_color", COLORS["panel"])
        kwargs.setdefault("text_color", COLORS["text"])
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
    style.theme_use("clam")
    style.configure("BoxLens.Treeview", background=color("panel"), fieldbackground=color("panel"),
                    foreground=color("text"), bordercolor=color("line"), lightcolor=color("panel"),
                    darkcolor=color("panel"), borderwidth=0, relief="flat", rowheight=31, font=(FONT, 10))
    style.configure("BoxLens.Treeview.Heading", background=color("subtle"), foreground=color("muted"),
                    borderwidth=0, relief="flat", padding=(9, 8), font=(FONT, 10, "bold"))
    style.map("BoxLens.Treeview", background=[("selected", color("selected"))],
              foreground=[("selected", color("text"))])
    style.map("BoxLens.Treeview.Heading", background=[("active", color("subtle"))])


class Table(ctk.CTkFrame):
    def __init__(self, parent, headers, widths=None, *, multiple=False):
        super().__init__(parent, fg_color=COLORS["panel"], corner_radius=8)
        columns = tuple(str(index) for index in range(len(headers)))
        self.rowconfigure(0, weight=1)
        self.columnconfigure(0, weight=1)
        self.tree = ttk.Treeview(self, columns=columns, show="headings",
                                 selectmode="extended" if multiple else "browse", style="BoxLens.Treeview")
        self.tree.grid(row=0, column=0, sticky="nsew", padx=(2, 0), pady=(2, 2))
        yscroll = ctk.CTkScrollbar(self, command=self.tree.yview, fg_color=COLORS["panel"],
                                  button_color=COLORS["line"], button_hover_color=COLORS["muted"])
        yscroll.grid(row=0, column=1, sticky="ns", padx=(0, 2))
        self.tree.configure(yscrollcommand=yscroll.set)
        for index, (key, title) in enumerate(zip(columns, headers)):
            self.tree.heading(key, text=title, anchor="w")
            width = widths[index] if widths else (210 if index == 0 else 104)
            self.tree.column(key, width=width, minwidth=40, stretch=index == 0, anchor="w")
        self.keys = {}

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


def choose_files(parent, samples, selected=()):
    samples = tuple(samples)
    known = {sample.key for sample in samples}
    chosen = known.intersection(selected)
    visible = []
    result = None
    window = dialog(parent, "选择图片文件", "740x565")
    window.minsize(560, 420)
    label(window, "选择图片文件", kind="section").pack(anchor="w", padx=20, pady=(16, 3))
    search = entry(window, placeholder_text="输入文件名或相对路径")
    search.pack(fill="x", padx=20, pady=(0, 8))
    actions = ctk.CTkFrame(window, fg_color="transparent")
    actions.pack(fill="x", padx=20)
    listing = Table(window, ("选中 · 文件", "划分", "框数"), widths=(390, 110, 70), multiple=True)
    listing.pack(fill="both", expand=True, padx=20, pady=10)
    bottom = ctk.CTkFrame(window, fg_color="transparent")
    bottom.pack(fill="x", padx=20, pady=(0, 15))
    count = label(bottom, kind="caption")
    count.pack(side="left")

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
        ("勾选高亮行", lambda: mark(listing.selected_keys())),
        ("取消勾选高亮行", lambda: mark(listing.selected_keys(), False)),
    ):
        button(actions, title, callback).pack(side="left", padx=(0, 6))
    button(bottom, "应用选择", accept, kind="primary").pack(side="right")
    button(bottom, "取消", window.destroy, kind="flat").pack(side="right", padx=6)
    label(bottom, "Ctrl 多选 · Shift 连选 · 空格切换", kind="caption").pack(side="right", padx=9)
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
        super().__init__(parent, fg_color="transparent")
        self.header = ctk.CTkFrame(self, fg_color="transparent")
        self.header.pack(fill="x", padx=24, pady=(20, 3))
        label(self.header, title, kind="title").pack(side="left")
        if description:
            label(self, description, kind="muted", anchor="w").pack(fill="x", padx=24, pady=(0, 9))
        self.body = ctk.CTkFrame(self, fg_color="transparent")
        self.body.pack(fill="both", expand=True, padx=24, pady=(7, 20))
