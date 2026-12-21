"""BoxLens desktop entry point and coordinated dataset workflows."""

from __future__ import annotations

from importlib.resources import files
import json
import os
import sys
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog
import webbrowser

import customtkinter as ctk
from PIL import Image, ImageTk

from ..data import Cancelled, file_digest, image_signature, refresh_sample_label, scan_dataset
from ..github import DEFAULT_UPDATE_REPOSITORY
from ..operations import OperationResult, export_batch, history, plan_edit, restore_operation, write_in_place
from ..split import create_dataset, export_dataset
from ..state import Project, load_negatives, save_negatives
from ..training import TrainingResult
from ..video import FrameExport
from .activity import DesktopNotifications, Jobs
from .ai import AIPage
from .annotation import AnnotationPage
from .common import (
    COLORS, PAGE_INSET,
    Page, Table, button, card, color, configure_tables, dialog, entry, font, frame, label,
)
from .evaluation import EvaluationPage, EvaluationSession
from .github import ModelCatalogPage
from .graphics import brand_image, icon
from .pages import BatchPage, OverviewPage, QualityPage, SplitPage, operation_name, plan_caption, preview_rows
from .recognition import RecognitionPage, RecognitionRun
from .settings import SettingsWindow
from .training import TrainingPage
from .video import VideoPage


NAVIGATION = (
    ("数据集", (("overview", "项目概览"), ("video", "视频截帧"), ("annotation", "手工标注"), ("quality", "数据质检"),
              ("batch", "批量操作"), ("split", "数据集划分"))),
    ("模型", (("ai", "AI 标注"), ("recognition", "模型识别"), ("training", "模型训练"),
            ("evaluation", "测试集评估"), ("models", "模型库"))),
)


class MainWindow(ctk.CTk):
    def __init__(self, state_root=None):
        super().__init__()
        self.state_root = (Path(state_root) if state_root else
                           Path(os.getenv("LOCALAPPDATA") or Path.home()) / "BoxLens" / "BoxLens")
        self.settings_path = self.state_root / "settings.json"
        self.settings = self._load_settings()
        ctk.set_appearance_mode(self.settings["appearance"])
        self.title("框镜 BoxLens")
        scale = self._get_window_scaling()
        width = min(1320, max(1010, int((self.winfo_screenwidth() - 50) / scale)))
        height = min(850, max(650, int((self.winfo_screenheight() - 95) / scale)))
        self.geometry(f"{width}x{height}")
        self.minsize(1010, 650)
        self.configure(fg_color=COLORS["base"])
        self.brand_photo = ImageTk.PhotoImage(brand_image(), master=self)
        self.iconphoto(True, self.brand_photo)
        self.dataset, self.project = None, None
        self._only_split = None
        self._evaluation_origin = None
        self.duplicates = False
        self.last_location = str(Path.home())
        self.trusted_checkpoints = set()
        self.settings_window = self.activity_window = None
        self.sponsor_window = None
        self.activity_table = None
        self.jobs = Jobs(self)
        self.notifications = DesktopNotifications()
        self.previous_mode = None
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.bind("<Control-o>", lambda event: self.choose_folder())
        self._build()
        self.apply_appearance()
        self.show_page("overview")
        self._theme_watch = self.after(1250, self._watch_theme)

    def _load_settings(self):
        default = {
            "appearance": "system", "notifications": True, "crosshair": True, "line_width": 2.0,
            "label_size": 13, "label_foreground": "#ffffff", "label_background": "#20252d",
            "label_opacity": 85, "shortcuts": {},
        }
        try:
            loaded = json.loads(self.settings_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            loaded = self._legacy_settings()
        except (OSError, ValueError):
            loaded = {}
        if isinstance(loaded, dict):
            default.update(loaded)
        if default["appearance"] not in {"system", "light", "dark"}:
            default["appearance"] = "system"
        return default

    def _legacy_settings(self):
        if sys.platform != "win32":
            return {}
        import winreg

        root = r"Software\BoxLens\BoxLens"

        def read(path, name):
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, root + path) as key:
                    value, _ = winreg.QueryValueEx(key, name)
                    return value
            except OSError:
                return None

        preferences = {}
        targets = {
            "appearance": ("", "appearance"), "notifications": (r"\tasks", "notifications"),
            "crosshair": (r"\annotation\style", "crosshair"),
            "line_width": (r"\annotation\style", "line_width"),
            "label_size": (r"\annotation\style", "label_size"),
            "label_opacity": (r"\annotation\style", "opacity"),
            "label_foreground": (r"\annotation\style", "text_color"),
            "label_background": (r"\annotation\style", "background"),
            "model_repository": (r"\github", "modelRepository"),
            "model_directory": (r"\github", "modelDirectory"),
            "update_repository": (r"\github", "updateRepository"),
            "include_prereleases": (r"\github", "includePrereleases"),
        }
        for target, location in targets.items():
            value = read(*location)
            if value is None:
                continue
            try:
                if target in {"crosshair", "notifications", "include_prereleases"}:
                    value = str(value).lower() in {"true", "1"}
                elif target == "line_width":
                    value = float(value)
                elif target in {"label_opacity", "label_size"}:
                    value = int(value)
            except (TypeError, ValueError):
                continue
            preferences[target] = value
        from .annotation import SHORTCUTS

        preferences["shortcuts"] = {name: value for name in SHORTCUTS
                                    if isinstance(value := read(r"\annotation\shortcuts", name), str)}
        return preferences

    def save_settings(self):
        self.state_root.mkdir(parents=True, exist_ok=True)
        temp = self.settings_path.with_suffix(".tmp")
        temp.write_text(json.dumps(self.settings, ensure_ascii=False, indent=2), encoding="utf-8")
        temp.replace(self.settings_path)

    def _build(self):
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(1, weight=1)
        self._build_navigation()

        top = frame(self, fg_color=COLORS["panel"])
        top.grid(row=0, column=1, sticky="ew")
        top.grid_columnconfigure(2, weight=1)
        label(top, "", image=icon("folder", 19), width=20).grid(row=0, column=0, padx=(PAGE_INSET, 8))
        label(top, "当前数据集", kind="caption").grid(row=0, column=1, padx=(0, 12))
        self.project_label = label(top, "未打开", kind="field", anchor="w", width=1)
        self.project_label.grid(row=0, column=2, sticky="ew", padx=(0, 10))
        button(top, "任务中心", self.show_activity, kind="flat", image=icon("tasks", 16), width=92).grid(
            row=0, column=3, padx=(0, 8))
        self.opener = button(top, "打开文件夹…", self.choose_folder, kind="primary", width=105)
        self.opener.grid(row=0, column=4, padx=(0, 8), pady=10)
        self.yaml_opener = button(top, "打开 YAML…", self.choose_yaml, width=97)
        self.yaml_opener.grid(row=0, column=5, padx=(0, 8), pady=10)
        self.paths_opener = button(top, "自定义路径…", self.choose_paths, kind="flat", width=94)
        self.paths_opener.grid(row=0, column=6, padx=(0, PAGE_INSET), pady=10)
        self.create_button = button(top, "新建…", self.choose_new_dataset, width=73)
        self.create_button.grid(row=0, column=7, padx=(0, PAGE_INSET), pady=10)
        frame(top, fg_color=COLORS["line"], height=1).grid(row=1, column=0, columnspan=8, sticky="ew")
        self.container = frame(self, fg_color=COLORS["base"])
        self.container.grid(row=1, column=1, sticky="nsew")
        self.container.grid_columnconfigure(0, weight=1)
        self.container.grid_rowconfigure(0, weight=1)
        self.pages = {
            key: page(self.container, self)
            for key, page in (("overview", OverviewPage), ("video", VideoPage), ("annotation", AnnotationPage),
                              ("quality", QualityPage), ("batch", BatchPage), ("split", SplitPage),
                              ("ai", AIPage), ("recognition", RecognitionPage), ("training", TrainingPage), ("evaluation", EvaluationPage),
                              ("models", ModelCatalogPage))
        }
        self.annotation = self.pages["annotation"]
        self.annotation.return_button.configure(command=self.return_to_evaluation)
        self.active_page = None
        self.cover = frame(self.container, fg_color=COLORS["base"])
        waiting = card(self.cover)
        waiting.place(relx=.5, rely=.44, anchor="center")
        label(waiting, "", image=icon("tasks", 30)).pack(pady=(24, 6))
        self.cover_title = label(waiting, "", kind="section", width=260)
        self.cover_title.pack(padx=18, pady=(0, 24))

        status_bar = frame(self, fg_color=COLORS["panel"])
        status_bar.grid(row=2, column=1, sticky="ew")
        frame(status_bar, fg_color=COLORS["line"], height=1).pack(fill="x")
        footer = frame(status_bar, height=33)
        footer.pack(fill="x", padx=PAGE_INSET)
        footer.pack_propagate(False)
        frame(footer, width=7, height=7, corner_radius=4, fg_color=COLORS["primary"]).pack(side="left", padx=(0, 8))
        self.status = label(footer, "就绪", kind="caption", anchor="w", width=1)
        self.status.pack(side="left", padx=(0, 6), fill="x", expand=True)
        self.cancel_button = button(footer, "取消", self.cancel_job, kind="flat", width=55, height=26)
        self.task_count = label(footer, kind="caption")
        self.progress = ctk.CTkProgressBar(footer, height=6, width=116, fg_color=COLORS["line"],
                                           progress_color=COLORS["primary"])

    def _build_navigation(self):
        sidebar = frame(self, fg_color=COLORS["panel"], width=198)
        sidebar.grid(row=0, column=0, rowspan=3, sticky="nsew")
        sidebar.grid_propagate(False)
        sidebar.grid_columnconfigure(0, weight=1)
        sidebar.grid_rowconfigure(1, weight=1)
        frame(sidebar, width=1, fg_color=COLORS["line"]).place(relx=1, relheight=1, anchor="ne")

        brand = frame(sidebar)
        brand.grid(row=0, column=0, sticky="ew", padx=17, pady=(15, 12))
        self.brand = ctk.CTkImage(brand_image(), size=(33, 33))
        label(brand, image=self.brand).pack(side="left")
        label(brand, "框镜 BoxLens", font=font(16, "bold")).pack(side="left", padx=9)

        pages_frame = frame(sidebar)
        pages_frame.grid(row=1, column=0, sticky="nsew")
        self.navigation = {}
        for group, pages in NAVIGATION:
            label(pages_frame, group, kind="caption").pack(anchor="w", padx=22, pady=(0, 5))
            for key, name in pages:
                control = self._nav_button(pages_frame, key, name, lambda value=key: self.show_page(value))
                control.pack(fill="x", padx=12)
                self.navigation[key] = control
            frame(pages_frame, height=7).pack(fill="x")

        links = frame(sidebar)
        links.grid(row=2, column=0, sticky="ew", padx=12, pady=(4, 3))
        self.sponsor_button = self._nav_button(links, "sponsor", "支持一下", self.show_sponsor)
        self.sponsor_button.pack(fill="x")
        self.repository_button = self._nav_button(links, "repository", "GitHub 仓库", self.open_repository)
        self.repository_button.pack(fill="x")

        footer = frame(sidebar)
        footer.grid(row=3, column=0, sticky="ew", padx=12, pady=(0, 13))
        frame(footer, height=1, fg_color=COLORS["line"]).pack(fill="x", padx=3, pady=(0, 9))
        self.settings_button = self._nav_button(footer, "settings", "设置", self.show_settings)
        self.settings_button.pack(fill="x")

    @staticmethod
    def _nav_button(parent, key, name, command):
        return button(parent, name, command, kind="flat", anchor="w", height=34, width=166,
                      image=icon(key, 17, COLORS["muted"]), font=font(13), border_spacing=6)

    @property
    def busy(self):
        return self.jobs.current is not None

    def show_page(self, key):
        if self._evaluation_origin and self.active_page == "annotation" and key != "annotation":
            self.return_to_evaluation(page=key)
            return
        if self.active_page:
            self.pages[self.active_page].grid_forget()
            self.navigation[self.active_page].configure(fg_color="transparent", text_color=COLORS["text"], font=font(13))
        self.active_page = key
        if key == "models":
            self.pages[key].sync_repository()
        self.navigation[key].configure(fg_color=COLORS["selected"], text_color=COLORS["primary"], font=font(13, "bold"))
        self.pages[key].grid(row=0, column=0, sticky="nsew")
        if self.busy and self.jobs.current[3]:
            self.cover.lift()

    def apply_appearance(self):
        ctk.set_appearance_mode(self.settings["appearance"])
        self._apply_native_style()

    def _watch_theme(self):
        self._apply_native_style()
        self._theme_watch = self.after(1250, self._watch_theme)

    def _apply_native_style(self):
        mode = ctk.get_appearance_mode()
        if mode == self.previous_mode:
            return
        self.previous_mode = mode
        configure_tables(self)
        if self.pages:
            self.apply_preferences()
        if sys.platform == "win32":
            try:
                from ctypes import windll
                from ctypes.wintypes import HWND
                import pywinstyles

                self.update_idletasks()
                parent = windll.user32.GetParent
                parent.argtypes = (HWND,)
                parent.restype = HWND
                hwnd = parent(self.winfo_id())
                if hwnd:
                    pywinstyles.apply_style(hwnd, "mica")
                    pywinstyles.apply_style(hwnd, mode.lower())
                    pywinstyles.change_header_color(hwnd, color("panel"))
                    pywinstyles.change_title_color(hwnd, color("text"))
            except (ImportError, OSError, ValueError, tk.TclError):
                pass

    def apply_preferences(self):
        for page in self.pages.values():
            if hasattr(page, "apply_preferences"):
                page.apply_preferences()

    def show_settings(self):
        if self.settings_window and self.settings_window.winfo_exists():
            self.settings_window.lift()
            return
        self.settings_window = SettingsWindow(self)

    def open_repository(self):
        try:
            if webbrowser.open(f"https://github.com/{DEFAULT_UPDATE_REPOSITORY}"):
                return
        except (OSError, webbrowser.Error):
            pass
        self.report_error("无法打开 BoxLens 仓库，请检查默认浏览器设置。")

    def show_sponsor(self):
        if self.sponsor_window and self.sponsor_window.winfo_exists():
            self.sponsor_window.lift()
            return
        try:
            with files("boxlens").joinpath("assets", "sponsor.jpg").open("rb") as source, Image.open(source) as image:
                code = image.crop((280, 136, 880, 736))
        except OSError:
            self.report_error("无法读取赞赏图，请检查 BoxLens 安装文件是否完整。")
            return
        width, height = 220, 240
        scale = self._get_window_scaling()
        popup_width = round((width + 12) * scale)
        popup_height = round((height + 36) * scale)
        left = max(0, min(self.sponsor_button.winfo_rootx(), self.winfo_screenwidth() - popup_width))
        top = max(0, min(self.sponsor_button.winfo_rooty() - popup_height, self.winfo_screenheight() - popup_height))
        window = self.sponsor_window = dialog(self, "赞助", f"{width}x{height}+{left}+{top}")
        window.resizable(False, False)
        picture = card(window)
        picture.pack(pady=(10, 6))
        label(picture, image=ctk.CTkImage(code, size=(180, 180))).pack(padx=2, pady=2)
        button(window, "关闭", window.destroy, width=76, height=30).pack()
        window.bind("<Escape>", lambda _event: window.destroy())

    def notice(self, message):
        self.status.configure(text=str(message))

    def report_error(self, message):
        self.notice(message)
        messagebox.showwarning("任务未完成", str(message), parent=self)

    def start_job(self, title, work, done, *, notify=False, blocking=True):
        return self.jobs.start(title, work, done, notify, blocking)

    def job_started(self, title, blocking):
        self.opener.configure(state="disabled")
        self.yaml_opener.configure(state="disabled")
        self.paths_opener.configure(state="disabled")
        if blocking:
            self.cover_title.configure(text=title)
            self.cover.place(relwidth=1, relheight=1)
            self.cover.lift()
            self.cover.focus_set()
        for control in (self.cancel_button, self.task_count, self.progress):
            control.pack(side="right", padx=4)
        self.cancel_button.configure(state="normal")
        self.refresh_activity()
        self.job_progress(0, 0, "正在准备")

    def job_progress(self, current, total, message):
        title = self.jobs.current[0] if self.jobs.current else ""
        if total > 0:
            self.progress.stop()
            self.progress.configure(mode="determinate")
            self.progress.set(min(1.0, max(0, current / total)))
            self.task_count.configure(text=f"{current:,} / {total:,} · {current / total:.0%}")
        elif self.progress.cget("mode") != "indeterminate":
            self.progress.configure(mode="indeterminate")
            self.progress.start()
            self.task_count.configure(text="处理中")
        self.notice(f"{title}  ·  {message}")
        if self.activity_window and self.activity_window.winfo_exists():
            self.activity_context.configure(text=f"{title}  ·  {message}  ·  {self.task_count.cget('text')}")

    def job_finished(self, title, value, notify):
        self.cover.place_forget()
        self.progress.stop()
        self.progress.configure(mode="determinate")
        self.opener.configure(state="normal")
        self.yaml_opener.configure(state="normal")
        self.paths_opener.configure(state="normal")
        for control in (self.cancel_button, self.task_count, self.progress):
            control.pack_forget()
        status, detail = "已完成", "完成"
        if isinstance(value, Exception):
            status = "已取消" if isinstance(value, Cancelled) else "失败"
            detail = str(value) or status
        elif isinstance(value, OperationResult):
            detail = f"已处理 {value.applied:,} 项 · 失败 {value.failed:,} 项 · 未处理 {value.pending:,} 项"
            status = "部分完成" if value.failed or value.pending else status
        elif isinstance(value, FrameExport):
            status, detail = value.status, value.summary
        elif isinstance(value, TrainingResult):
            detail = f"{value.epochs_completed} 轮 · {value.directory}"
        elif isinstance(value, RecognitionRun):
            status, detail = value.status, value.summary
        elif isinstance(value, EvaluationSession):
            run = value.runs[0]
            detail = f"{len(value.runs)} 个模型 · 已评估 {len(run.images):,} 张 · 跳过 {len(run.skipped):,} 张"
        elif isinstance(value, Path):
            detail = str(value)
        self.notice(f"{title}  ·  {detail}")
        if notify and status != "已取消" and self.settings["notifications"]:
            self.notifications.notify(f"框镜 · {title}：{status}", detail)
        return status, detail

    def cancel_job(self):
        self.cancel_button.configure(state="disabled")
        self.jobs.cancel()
        if self.activity_window and self.activity_window.winfo_exists():
            self.activity_cancel.configure(state="disabled")

    def show_activity(self):
        if self.activity_window and self.activity_window.winfo_exists():
            self.activity_window.lift()
            return
        window = self.activity_window = dialog(self, "任务中心", "750x435")
        page = Page(window, "任务中心")
        page.pack(fill="both", expand=True)
        self.activity_cancel = button(page.header, "取消当前任务", self.cancel_job, width=115)
        self.activity_cancel.pack()
        self.activity_context = label(page.body, "", kind="muted", anchor="w", wraplength=640)
        self.activity_context.pack(fill="x", pady=(0, 8))
        self.activity_table = Table(page.body, ("任务", "状态", "结果", "时间"), (150, 74, 300, 78),
                                    empty="本次运行暂无任务记录")
        self.activity_table.pack(fill="both", expand=True)
        self.refresh_activity()

    def refresh_activity(self):
        if self.activity_window and self.activity_window.winfo_exists():
            self.activity_context.configure(text=self.status.cget("text") if self.busy else "当前没有运行中的任务")
            self.activity_table.set_rows(self.jobs.entries)
            running = self.busy and not self.jobs.current[-1].is_set()
            self.activity_cancel.configure(state="normal" if running else "disabled")

    def choose_folder(self):
        if self.busy:
            return
        path = filedialog.askdirectory(parent=self, initialdir=self.last_location)
        if path:
            self.open_path(path)

    def choose_yaml(self):
        if self.busy:
            return
        path = filedialog.askopenfilename(parent=self, initialdir=self.last_location, filetypes=[("YOLO YAML", "*.yaml *.yml")])
        if path:
            self.open_path(path)

    def choose_paths(self):
        if self.busy:
            return
        window = dialog(self, "自定义数据路径", "704x303")
        window.minsize(580, 282)
        page = Page(window, "自定义数据路径")
        page.pack(fill="both", expand=True)
        form = card(page.body)
        form.pack(fill="x")
        fields = []
        for i, title in enumerate(("图片目录", "标签目录", "类别表")):
            row = frame(form)
            row.pack(fill="x", padx=13, pady=(10, 0) if i < 2 else (10, 12))
            value = tk.StringVar(master=window)
            fields.append(value)
            label(row, title, kind="field", width=70, anchor="w").pack(side="left")
            entry(row, textvariable=value, width=1).pack(side="left", fill="x", expand=True)

            def select(var=value, mode=i):
                path = (filedialog.askopenfilename(parent=window, filetypes=[("类别表", "*.txt *.yaml *.yml")])
                        if mode == 2 else filedialog.askdirectory(parent=window))
                if path:
                    var.set(path)

            button(row, "浏览…", select).pack(side="left", padx=(7, 0))

        def apply():
            values = tuple(field.get().strip() for field in fields)
            if not all(values):
                messagebox.showwarning("自定义数据路径", "请选择图片、标签目录和类别表。", parent=window)
                return
            images, labels, classes = map(Path, values)
            window.destroy()
            self._open_project(Project(images, images, labels, classes))

        button(page.header, "打开数据集", apply, kind="primary", width=98).pack(side="right")
        button(page.header, "取消", window.destroy, kind="flat", width=56).pack(side="right", padx=(0, 7))
        window.grab_set()

    def choose_new_dataset(self):
        if self.busy or not self.annotation.discard_if_confirmed():
            return
        window = dialog(self, "新建 YOLO 数据集", "600x410")
        page = Page(window, "新建 YOLO 数据集")
        page.pack(fill="both", expand=True)
        images = ()
        selected = tk.StringVar(window, value="未选择图片")
        image_row = frame(page.body)
        image_row.pack(fill="x", pady=(0, 10))
        entry(image_row, textvariable=selected, state="readonly", width=1).pack(side="left", fill="x", expand=True)

        def choose_images():
            nonlocal images
            paths = filedialog.askopenfilenames(parent=window, initialdir=self.last_location,
                                                 filetypes=[("图片", "*.png *.jpg *.jpeg *.bmp")])
            if paths:
                images = paths
                selected.set(f"已选择 {len(paths):,} 张图片")

        button(image_row, "选择图片…", choose_images, width=105).pack(side="left", padx=(8, 0))
        label(page.body, "类别名称，每行一个", kind="field").pack(anchor="w", pady=(0, 5))
        categories = ctk.CTkTextbox(page.body, fg_color=COLORS["panel"], border_width=1, border_color=COLORS["line"])
        categories.pack(fill="both", expand=True)

        def submit():
            names = tuple(line.strip() for line in categories.get("1.0", "end").splitlines() if line.strip())
            if not images or not names:
                messagebox.showwarning("新建数据集", "请选择图片并填写至少一个类别。", parent=window)
                return
            destination = self._destination("", root=Path(self.last_location) / "yolo-dataset", parent=window)
            if destination is not None:
                window.destroy()
                self.start_job("新建数据集", lambda progress, stop:
                               create_dataset(images, names, destination, progress=progress, cancelled=stop),
                               self.open_path, notify=True)

        button(page.header, "创建…", submit, kind="primary", width=80).pack(side="right")
        window.grab_set()

    def open_path(self, path):
        self._open_project(Project(Path(path)))

    def _open_project(self, project, *, focus_path=None, only_split=None):
        if self.busy or not self.annotation.discard_if_confirmed():
            return

        def finish(dataset):
            sample = next((item for item in dataset.samples if item.image_path == focus_path), None)
            if focus_path is not None and sample is None:
                self.notice("当前数据集中找不到评估图片。")
                return
            origin = self._evaluation_origin
            if sample and origin is None and self.project:
                current = self.annotation.current_sample
                origin = (self.project, self._only_split, self.duplicates, self.last_location,
                          current.key if current else None)
            self._evaluation_origin = origin if sample else None
            self.project = project
            self._only_split = only_split
            self.duplicates = False
            self.last_location = str(dataset.root)
            self._set_dataset(dataset, sample.key if sample else None)
            if sample:
                self._show_evaluation_annotation()
                return
            self.show_page("overview")
            self.annotation.return_button.pack_forget()
            self.notice(f"已打开 {len(dataset.samples):,} 张图片")

        self._scan(project, False, finish, only_split=only_split)

    def _scan(self, project, duplicates, finish, *, verify_images=False, only_split=None):
        directory = project.state_dir(self.state_root / "projects")
        self.start_job("扫描数据集", lambda progress, stop:
                       scan_dataset(project.source, **project.scan_options(), negatives=load_negatives(directory),
                                    find_duplicates=duplicates, verify_images=verify_images, only_split=only_split,
                                    progress=progress, cancelled=stop), finish)

    def _state_dir(self):
        return self.project.state_dir(self.state_root / "projects")

    def _set_dataset(self, dataset, focus_key=None):
        self.dataset = dataset
        for key, page in self.pages.items():
            if key == "annotation":
                page.set_dataset(dataset, focus_key)
            elif hasattr(page, "set_dataset"):
                page.set_dataset(dataset)
        self.title(f"框镜 BoxLens — {dataset.root.name}")
        self.project_label.configure(text=dataset.root.name)

    def rescan(self, *, duplicates=None, verify_images=False):
        if self.project and not self.busy and self.annotation.discard_if_confirmed():
            if duplicates is not None:
                self.duplicates = duplicates
            self._scan(self.project, self.duplicates, self._set_dataset, verify_images=verify_images,
                       only_split=self._only_split)

    def show_issue(self, issue):
        if issue.sample_key and self.annotation.focus_sample(issue.sample_key, issue.line):
            self.show_page("annotation")

    def annotate_evaluation_sample(self, project, sample, classes, *, standalone):
        if self.busy:
            return
        if self.dataset and self.dataset.classes == classes:
            current = next((item for item in self.dataset.samples if item.image_path == sample.image_path
                            and item.label_path == sample.label_path), None)
            if current:
                if self.annotation.focus_sample(current.key):
                    self._show_evaluation_annotation()
                return
        self._open_project(project, focus_path=sample.image_path, only_split=None if standalone else "test")

    def _show_evaluation_annotation(self):
        self.annotation.return_button.pack(side="right", padx=(0, 4))
        self.show_page("annotation")

    def return_to_evaluation(self, *, page="evaluation"):
        if self.busy or not self.annotation.discard_if_confirmed():
            return

        def finish():
            self.annotation.return_button.pack_forget()
            self.show_page(page)
            if page == "evaluation":
                self.pages["evaluation"].return_from_annotation()

        if self._evaluation_origin is None:
            finish()
            return
        project, only_split, duplicates, location, key = self._evaluation_origin

        def restore(dataset):
            self._evaluation_origin = None
            self.project, self._only_split, self.duplicates, self.last_location = project, only_split, duplicates, location
            self._set_dataset(dataset, key)
            finish()

        self._scan(project, duplicates, restore, only_split=only_split)

    def save_annotation(self, sample, boxes, resolve_invalid=False, *, focus_key=None):
        if not self.project or self.busy:
            return False
        directory, dataset = self._state_dir(), self.dataset

        def work(progress, stop):
            plan = plan_edit(dataset, sample, boxes, resolve_invalid=resolve_invalid)
            if plan.skipped:
                raise ValueError(plan.skipped[0][1])
            if plan.changes:
                result = write_in_place(plan, directory, progress=progress, cancelled=stop)
                if result.failed or result.pending:
                    raise ValueError(result.messages[0] if result.messages else "标注写入未完成。")
            negatives = load_negatives(directory)
            if boxes and negatives.pop(sample.key, None) is not None:
                save_negatives(directory, negatives)
            return refresh_sample_label(dataset, sample, negatives.get(sample.key))

        return self.start_job("保存标注", work, lambda updated: self._set_dataset(updated, focus_key or sample.key))

    def review_negative(self, sample, confirm):
        directory, dataset = self._state_dir(), self.dataset

        def work(progress, stop):
            if image_signature(sample.image_path) != sample.image_signature or (
                confirm and file_digest(sample.label_path) != sample.label_digest
            ):
                raise ValueError("文件在扫描后发生变化。请重新扫描后再确认。")
            negatives = load_negatives(directory)
            if confirm:
                negatives[sample.key] = sample.image_signature
            else:
                negatives.pop(sample.key, None)
            save_negatives(directory, negatives)
            return refresh_sample_label(dataset, sample, negatives.get(sample.key))

        return self.start_job("更新复核状态", work, lambda updated: self._set_dataset(updated, sample.key))

    def _destination(self, suffix, *, root=None, parent=None):
        root = root or self.dataset.root
        parent = parent or self
        folder = filedialog.askdirectory(parent=parent, title="选择输出目录的上级文件夹", initialdir=str(root.parent))
        if not folder:
            return None
        name = simpledialog.askstring("新建输出目录", "输入新目录的名称", initialvalue=root.name + suffix, parent=parent)
        if not name or not name.strip():
            return None
        name = name.strip()
        if name in {".", ".."} or any(char in name for char in '<>:"/\\|?*') or name.endswith("."):
            self.report_error("请输入有效的 Windows 目录名称。")
            return None
        return Path(folder) / name

    def _can_export(self):
        if self.busy or not self.dataset:
            return False
        if self.annotation.dirty:
            self.report_error("请先保存或放弃尚未保存的标注。")
            return False
        return True

    def save_split(self, plan):
        if not plan or not self._can_export():
            return
        destination = self._destination("_split")
        if destination is None:
            return
        data = self.dataset

        def finish(path):
            if messagebox.askyesno("已导出", f"已保存到\n{path}\n\n是否用这份数据开始训练？", parent=self):
                self.pages["training"].set_data_yaml(path / "data.yaml")
                self.show_page("training")

        self.start_job("导出数据集", lambda progress, stop:
                       export_dataset(data, plan.entries, destination, progress=progress, cancelled=stop), finish, notify=True)

    def apply_batch(self, plan, *, inplace):
        if not self._can_export():
            return
        if inplace:
            if not messagebox.askyesno("确认就地写入", f"将先备份，再修改 {len(plan.changes):,} 张图片的标签。继续？",
                                       default="no", parent=self):
                return
            directory = self._state_dir()
            self.start_job("应用标注修改", lambda progress, stop:
                           write_in_place(plan, directory, progress=progress, cancelled=stop),
                           self._write_finished, notify=True)
        else:
            destination = self._destination("_edited")
            if destination is not None:
                data = self.dataset
                self.start_job("导出标注副本", lambda progress, stop:
                               export_batch(data, plan, destination, progress=progress, cancelled=stop),
                               lambda path: self.notice(f"已保存到 {path}"), notify=True)

    def _write_finished(self, result):
        if result.failed or result.pending:
            detail = f"已处理 {result.applied:,} 项 · 失败 {result.failed:,} 项 · 未处理 {result.pending:,} 项"
            messagebox.showwarning("操作未全部完成", detail + "\n\n" + "\n".join(result.messages[:5]), parent=self)
        if self.project:
            self._scan(self.project, self.duplicates, self._set_dataset, only_split=self._only_split)

    def show_history(self):
        if not self.project:
            self.notice("打开数据集后可查看操作历史。")
            return
        directory = self._state_dir()
        self.start_job("读取操作历史", lambda _progress, _stop: history(directory), self._history_dialog)

    def _history_dialog(self, records):
        window = dialog(self, "操作历史", "790x450")
        page = Page(window, "操作历史")
        page.pack(fill="both", expand=True)
        listing = Table(page.body, ("时间", "操作", "完成", "失败", "未处理", "可恢复"), (178, 156, 68, 68, 80, 85),
                        empty="此数据集暂无操作记录")
        listing.pack(fill="both", expand=True)
        listing.set_rows((item.timestamp, operation_name(item.action), item.applied, item.failed, item.pending,
                          "是" if item.restorable else "否") for item in records)

        def restore():
            keys = listing.selected_keys()
            if not keys or not records[keys[0]].restorable or not self._can_export():
                return
            if not messagebox.askyesno("恢复标签", "确定恢复所选操作？外部另行修改过的文件会被跳过。", parent=window):
                return
            directory, identifier = self._state_dir(), records[keys[0]].operation_id
            window.destroy()
            self.start_job("恢复原标签", lambda progress, stop:
                           restore_operation(directory, identifier, progress=progress, cancelled=stop), self._write_finished,
                           notify=True)

        restore_button = button(page.header, "恢复所选操作", restore, kind="primary", width=122, state="disabled")
        restore_button.pack(side="right")

        def update_restore(_event):
            keys = listing.selected_keys()
            restore_button.configure(state="normal" if keys and records[keys[0]].restorable else "disabled")

        listing.tree.bind("<<TreeviewSelect>>", update_restore)
        window.grab_set()

    def confirm_checkpoint(self, path):
        path = Path(path).absolute()
        try:
            key = path, image_signature(path)
        except OSError as error:
            self.report_error(f"无法读取模型：{error}")
            return False
        if key not in self.trusted_checkpoints:
            if not messagebox.askyesno("确认模型来源",
                                       f"{path.name}\n\n加载 .pt 可能执行检查点内的代码。确认它由你训练或来自可信发布者？",
                                       parent=self, default="no"):
                return False
            self.trusted_checkpoints.add(key)
        return True

    def use_model(self, path, purpose, *, data_yaml=None):
        if purpose == "training":
            self.pages["training"].set_weights(path)
            self.show_page("training")
        elif purpose == "ai":
            self.pages["ai"].set_model(path)
            self.show_page("ai")
        elif purpose == "recognition":
            self.show_page("recognition")
            self.pages["recognition"].set_model(path)
        elif purpose == "evaluation":
            page = self.pages["evaluation"]
            if data_yaml is not None:
                page.set_source(data_yaml)
            page.set_model(path)
            self.show_page("evaluation")

    def show_ai_preview(self, plan):
        if not plan.changes:
            self.notice("没有可写入的候选框，请检查类别映射和所选范围。")
            return
        window = dialog(self, "AI 标注写入预览", "755x475")
        page = Page(window, "AI 标注写入预览", plan_caption(plan))
        page.pack(fill="both", expand=True)
        listing = Table(page.body, ("图片", "原框数", "新框数", "变更"))
        listing.set_rows(preview_rows(plan))
        listing.pack(fill="both", expand=True)

        def apply(inplace):
            window.destroy()
            self.apply_batch(plan, inplace=inplace)

        button(page.header, "导出副本", lambda: apply(False), kind="primary").pack(side="right")
        button(page.header, "就地应用", lambda: apply(True), kind="danger").pack(side="right", padx=(0, 7))
        window.grab_set()

    def close(self):
        if self.busy:
            self.notice("请先取消任务或等待任务结束。")
        elif self.annotation.discard_if_confirmed():
            self.destroy()

    def destroy(self):
        self.after_cancel(self._theme_watch)
        self.notifications.close()
        super().destroy()
