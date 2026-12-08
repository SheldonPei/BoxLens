"""Unified appearance, annotation, notification, and update preferences."""

import tkinter as tk
from tkinter import colorchooser

import customtkinter as ctk

from ..github import parse_repository
from .annotation import SHORTCUTS, shortcut_sequence
from .common import COLORS, NumberEntry, button, card, check, combo, entry, label
from .github import UpdatesPanel


class SettingsWindow(ctk.CTkToplevel):
    def __init__(self, host):
        super().__init__(host, fg_color=COLORS["base"])
        self.title("设置 · 框镜")
        self.geometry("730x635")
        self.minsize(610, 510)
        self.transient(host)
        label(self, "设置", kind="title").pack(anchor="w", padx=20, pady=(14, 3))
        tabs = ctk.CTkTabview(self, fg_color=COLORS["base"], segmented_button_selected_color=COLORS["selected"],
                              segmented_button_selected_hover_color=COLORS["selected"],
                              segmented_button_unselected_color=COLORS["subtle"],
                              segmented_button_unselected_hover_color=COLORS["selected"],
                              text_color=COLORS["text"])
        tabs.pack(fill="both", expand=True, padx=16, pady=(0, 8))
        general = tabs.add("常规")
        annotation = tabs.add("标注与快捷键")
        updates = tabs.add("关于与更新")
        self.general(general, host)
        self.annotation(annotation, host)
        UpdatesPanel(updates, host).pack(fill="both", expand=True)
        button(self, "关闭", self.destroy).pack(side="right", padx=18, pady=(0, 13))

    def general(self, parent, host):
        appearance = card(parent)
        appearance.pack(fill="x", pady=6)
        label(appearance, "外观", kind="section").grid(row=0, column=0, sticky="w", padx=15, pady=(8, 5))
        appearance.grid_columnconfigure(0, weight=1)
        themes = {"跟随 Windows": "system", "浅色": "light", "深色": "dark"}

        def change_theme(value):
            host.settings["appearance"] = themes[value]
            host.save_settings()
            host.apply_appearance()

        mode = combo(appearance, themes, command=change_theme)
        mode.set(next(name for name, key in themes.items() if key == host.settings["appearance"]))
        mode.grid(row=0, column=1, padx=15, pady=(8, 5))
        label(appearance, "恢复工作区的默认面板位置", kind="muted").grid(
            row=1, column=0, sticky="w", padx=15, pady=(0, 8))

        def reset_layouts():
            for page in host.pages.values():
                if hasattr(page, "reset_layout"):
                    page.reset_layout()

        button(appearance, "恢复默认布局", reset_layouts, width=114).grid(
            row=1, column=1, padx=15, pady=(0, 8))

        notify = card(parent)
        notify.pack(fill="x", pady=6)
        label(notify, "通知", kind="section").pack(anchor="w", padx=15, pady=(8, 4))
        enabled = tk.BooleanVar(value=host.settings["notifications"], master=notify)

        def save_notify():
            host.settings["notifications"] = enabled.get()
            host.save_settings()

        check(notify, "后台任务完成或失败时发送系统通知", variable=enabled, command=save_notify).pack(
            anchor="w", padx=15, pady=(0, 12))
        models = card(parent)
        models.pack(fill="x", pady=6)
        label(models, "模型仓库", kind="section").pack(anchor="w", padx=15, pady=(8, 5))
        form = ctk.CTkFrame(models, fg_color="transparent")
        form.pack(fill="x", padx=15, pady=(0, 10))
        value = tk.StringVar(master=form, value=host.settings.get("model_repository", ""))
        entry(form, textvariable=value, placeholder_text="例如 SheldonPei/BoxLens-Models").pack(side="left", fill="x", expand=True)

        def save_repo():
            try:
                host.settings["model_repository"] = parse_repository(value.get()) if value.get().strip() else ""
            except ValueError as error:
                host.report_error(str(error))
                return
            host.save_settings()
            host.pages["models"].sync_repository()
            host.notice("已保存模型仓库。")

        button(form, "保存", save_repo, width=65).pack(side="left", padx=(7, 0))

    def annotation(self, parent, host):
        pane = ctk.CTkScrollableFrame(parent, fg_color=COLORS["panel"], corner_radius=10)
        pane.pack(fill="both", expand=True, pady=5)
        pane.grid_columnconfigure(1, weight=1)
        label(pane, "画布显示", kind="section").grid(row=0, column=0, sticky="w", padx=12, pady=(6, 5))
        crossed = tk.BooleanVar(value=host.settings["crosshair"], master=pane)
        check(pane, "显示十字辅助线", variable=crossed).grid(row=1, column=0, columnspan=2, sticky="w", padx=12, pady=4)
        fields = {}
        for row, (key, name, maximum, minimum, step, decimals) in enumerate((
            ("line_width", "框线宽度 (px)", 8, .5, .5, 1),
            ("label_size", "标签字号 (px)", 40, 8, 1, None),
            ("label_opacity", "标签背景不透明度 (%)", 100, 0, 5, None),
        ), 2):
            label(pane, name, kind="muted").grid(row=row, column=0, sticky="w", padx=12, pady=4)
            field = NumberEntry(pane, host.settings[key], minimum=minimum, maximum=maximum, step=step, decimals=decimals)
            field.grid(row=row, column=1, sticky="ew", padx=(8, 11), pady=4)
            fields[key] = field

        swatches = {key: host.settings[key] for key in ("label_foreground", "label_background")}
        for row, (key, name) in enumerate((("label_foreground", "标签文字颜色"), ("label_background", "标签背景颜色")), 5):
            label(pane, name, kind="muted").grid(row=row, column=0, sticky="w", padx=12, pady=4)
            control = button(pane, swatches[key])
            control.grid(row=row, column=1, sticky="ew", padx=(8, 11), pady=3)

            def pick(key=key, control=control):
                _, value = colorchooser.askcolor(color=swatches[key], parent=pane.winfo_toplevel())
                if value:
                    swatches[key] = value
                    control.configure(text=value)

            control.configure(command=pick)

        label(pane, "快捷键", kind="section").grid(row=7, column=0, sticky="w", padx=12, pady=(10, 0))
        label(pane, "输入 Ctrl+S、F 等按键组合，留空可停用。", kind="muted").grid(
            row=8, column=0, columnspan=2, sticky="w", padx=12, pady=(0, 5))
        shortcuts = {}
        for row, (key, (name, default)) in enumerate(SHORTCUTS.items(), 9):
            label(pane, name, kind="muted").grid(row=row, column=0, sticky="w", padx=12, pady=4)
            value = tk.StringVar(master=pane, value=host.settings["shortcuts"].get(key, default))
            entry(pane, textvariable=value).grid(row=row, column=1, sticky="ew", padx=(8, 11), pady=4)
            shortcuts[key] = value

        def save():
            try:
                values = {key: field.value() for key, field in fields.items()}
                bindings = {}
                used = set()
                for key, value in shortcuts.items():
                    text = value.get().strip()
                    normalized = shortcut_sequence(text) if text else None
                    if text and not normalized:
                        raise ValueError(f"无法识别快捷键 {text}。")
                    if normalized and normalized in used:
                        raise ValueError(f"快捷键 {text} 重复。")
                    if normalized:
                        used.add(normalized)
                    bindings[key] = text
            except (ValueError, tk.TclError) as error:
                host.report_error(str(error))
                return
            host.settings.update(values, **swatches, crosshair=crossed.get(), shortcuts=bindings)
            host.save_settings()
            host.apply_preferences()
            host.notice("已应用标注设置。")

        def reset_shortcuts():
            for key, (_, default) in SHORTCUTS.items():
                shortcuts[key].set(default)

        actions = ctk.CTkFrame(parent, fg_color="transparent")
        actions.pack(fill="x", pady=(3, 7))
        button(actions, "应用标注设置", save, kind="primary", width=124).pack(side="right")
        button(actions, "恢复默认快捷键", reset_shortcuts, kind="flat", width=130).pack(side="right", padx=6)
