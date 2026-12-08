"""BoxLens desktop entry point and coordinated dataset workflows."""

from __future__ import annotations

import json
import os
import sys
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog

import customtkinter as ctk
from PIL import ImageTk

from ..data import Cancelled, file_digest, image_signature, refresh_sample_label, scan_dataset
from ..operations import OperationResult, export_batch, history, plan_edit, restore_operation, write_in_place
from ..split import export_dataset
from ..state import Project, load_negatives, save_negatives
from ..training import TrainingResult
from .activity import DesktopNotifications, Jobs, brand_image
from .ai import AIPage
from .annotation import AnnotationPage
from .common import COLORS, Table, button, color, configure_tables, dialog, entry, label
from .github import ModelCatalogPage
from .pages import BatchPage, OverviewPage, QualityPage, SplitPage, operation_name, plan_caption, preview_rows
from .settings import SettingsWindow
from .training import TrainingPage


NAVIGATION = (
    ("overview", "项目概览"), ("annotation", "手工标注"), ("quality", "数据质检"),
    ("batch", "批量操作"), ("split", "数据集划分"), ("ai", "AI 标注"),
    ("training", "模型训练"), ("models", "模型库"),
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
        self.geometry("1320x850")
        self.minsize(1010, 650)
        self.configure(fg_color=COLORS["base"])
        self.brand_photo = ImageTk.PhotoImage(brand_image(), master=self)
        self.iconphoto(True, self.brand_photo)
        self.dataset, self.project = None, None
        self.duplicates = False
        self.last_location = str(Path.home())
        self.trusted_checkpoints = set()
        self.settings_window = self.activity_window = None
        self.activity_table = None
        self.jobs = Jobs(self)
        self.notifications = DesktopNotifications()
        self.previous_mode = None
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.bind("<Control-o>", lambda event: self.choose_folder())
        self._build()
        self.apply_appearance()
        self.show_page("overview")
        self.after(1250, self._watch_theme)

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
        sidebar = ctk.CTkFrame(self, fg_color=COLORS["panel"], corner_radius=0, width=192)
        sidebar.grid(row=0, column=0, rowspan=3, sticky="nsew")
        sidebar.grid_propagate(False)
        sidebar.grid_columnconfigure(0, weight=1)
        sidebar.grid_rowconfigure(11, weight=1)
        brand = ctk.CTkFrame(sidebar, fg_color="transparent")
        brand.grid(row=0, column=0, sticky="ew", padx=15, pady=(19, 17))
        self.brand = ctk.CTkImage(brand_image(), size=(31, 31))
        label(brand, "", image=self.brand).pack(side="left")
        label(brand, "框镜 BoxLens", kind="section").pack(side="left", padx=7)
        self.navigation = {}
        for row, (key, name) in enumerate(NAVIGATION, 1):
            control = button(sidebar, name, lambda value=key: self.show_page(value), kind="flat",
                             anchor="w", width=145, height=35)
            control.grid(row=row, column=0, padx=11, pady=2, sticky="ew")
            self.navigation[key] = control
        button(sidebar, "设置", self.show_settings, kind="flat", anchor="w").grid(
            row=12, column=0, padx=11, pady=(3, 12), sticky="ew")

        top = ctk.CTkFrame(self, fg_color=COLORS["panel"], corner_radius=0)
        top.grid(row=0, column=1, sticky="ew", padx=(1, 0))
        label(top, "数据集", kind="caption").pack(side="left", padx=(23, 7), pady=12)
        self.project_label = label(top, "尚未打开", kind="body", anchor="w")
        self.project_label.pack(side="left", fill="x", expand=True)
        self.opener = button(top, "打开数据集 ▾", self.show_open_menu, kind="primary", width=124)
        self.opener.pack(side="right", padx=22, pady=10)
        self.container = ctk.CTkFrame(self, fg_color=COLORS["base"], corner_radius=0)
        self.container.grid(row=1, column=1, sticky="nsew")
        self.container.grid_columnconfigure(0, weight=1)
        self.container.grid_rowconfigure(0, weight=1)
        self.pages = {
            key: page(self.container, self)
            for key, page in (("overview", OverviewPage), ("annotation", AnnotationPage),
                              ("quality", QualityPage), ("batch", BatchPage), ("split", SplitPage),
                              ("ai", AIPage), ("training", TrainingPage), ("models", ModelCatalogPage))
        }
        self.annotation = self.pages["annotation"]
        self.active_page = None
        self.cover = ctk.CTkFrame(self.container, fg_color=COLORS["base"], corner_radius=0)
        self.cover_title = label(self.cover, "", kind="section")
        self.cover_title.place(relx=.5, rely=.41, anchor="center")
        label(self.cover, "任务执行中，可在下方查看进度。", kind="muted").place(relx=.5, rely=.47, anchor="center")

        footer = ctk.CTkFrame(self, fg_color=COLORS["panel"], height=46, corner_radius=0)
        footer.grid(row=2, column=1, sticky="ew", padx=(1, 0))
        self.status = label(footer, "就绪", kind="caption", anchor="w")
        self.status.pack(side="left", padx=(17, 6), fill="x", expand=True)
        button(footer, "任务中心", self.show_activity, kind="flat", width=90).pack(side="right", padx=(3, 16), pady=5)
        self.cancel_button = button(footer, "取消", self.cancel_job, kind="flat", width=56)
        self.task_count = label(footer, kind="caption")
        self.progress = ctk.CTkProgressBar(footer, height=7, width=122, progress_color=COLORS["primary"])

    @property
    def busy(self):
        return self.jobs.current is not None

    def show_page(self, key):
        if self.active_page:
            self.pages[self.active_page].grid_remove()
            self.navigation[self.active_page].configure(fg_color="transparent")
        self.active_page = key
        if key == "models":
            self.pages[key].sync_repository()
        self.navigation[key].configure(fg_color=COLORS["selected"])
        self.pages[key].grid(row=0, column=0, sticky="nsew")
        if self.busy and self.jobs.current[3]:
            self.cover.lift()

    def show_open_menu(self):
        menu = tk.Menu(self, tearoff=False, background=color("panel"), foreground=color("text"),
                       activebackground=color("selected"), activeforeground=color("text"))
        for name, command in (("打开数据集文件夹…", self.choose_folder), ("打开 data.yaml…", self.choose_yaml),
                              ("自定义数据路径…", self.choose_paths)):
            menu.add_command(label=name, command=command)
        try:
            menu.tk_popup(self.opener.winfo_rootx(), self.opener.winfo_rooty() + self.opener.winfo_height())
        finally:
            menu.grab_release()
            menu.destroy()

    def apply_appearance(self):
        ctk.set_appearance_mode(self.settings["appearance"])
        self._apply_native_style()

    def _watch_theme(self):
        self._apply_native_style()
        self.after(1250, self._watch_theme)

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

    def notice(self, message):
        self.status.configure(text=str(message))

    def report_error(self, message):
        self.notice(message)
        messagebox.showwarning("任务未完成", str(message), parent=self)

    def start_job(self, title, work, done, *, notify=False, blocking=True):
        return self.jobs.start(title, work, done, notify, blocking)

    def job_started(self, title, blocking):
        self.opener.configure(state="disabled")
        if blocking:
            self.cover_title.configure(text=title)
            self.cover.place(relwidth=1, relheight=1)
            self.cover.lift()
            self.cover.focus_set()
        for control in (self.cancel_button, self.task_count, self.progress):
            control.pack(side="right", padx=4)
        self.cancel_button.configure(state="normal")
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
        for control in (self.cancel_button, self.task_count, self.progress):
            control.pack_forget()
        status, detail = "已完成", "完成"
        if isinstance(value, Exception):
            status = "已取消" if isinstance(value, Cancelled) else "失败"
            detail = str(value) or status
        elif isinstance(value, OperationResult):
            detail = f"已处理 {value.applied:,} 项 · 失败 {value.failed:,} 项 · 未处理 {value.pending:,} 项"
            status = "部分完成" if value.failed or value.pending else status
        elif isinstance(value, TrainingResult):
            detail = f"{value.epochs_completed} 轮 · {value.directory}"
        elif isinstance(value, Path):
            detail = str(value)
        self.notice(f"{title}  ·  {detail}")
        if notify and status != "已取消" and self.settings["notifications"]:
            self.notifications.notify(f"框镜 · {title}：{status}", detail)
        return status, detail

    def cancel_job(self):
        self.cancel_button.configure(state="disabled")
        self.jobs.cancel()

    def show_activity(self):
        if self.activity_window and self.activity_window.winfo_exists():
            self.activity_window.lift()
            return
        window = self.activity_window = dialog(self, "任务中心", "730x435")
        self.activity_context = label(window, "", kind="muted", anchor="w", wraplength=640)
        self.activity_context.pack(fill="x", padx=16, pady=12)
        self.activity_table = Table(window, ("任务", "状态", "结果", "时间"), (160, 74, 310, 80))
        self.activity_table.pack(fill="both", expand=True, padx=16, pady=(0, 12))
        button(window, "取消当前任务", self.cancel_job, width=128).pack(side="right", padx=16, pady=(0, 12))
        self.refresh_activity()

    def refresh_activity(self):
        if self.activity_window and self.activity_window.winfo_exists():
            self.activity_context.configure(text=self.status.cget("text") if self.busy else "当前没有运行中的任务")
            self.activity_table.set_rows(self.jobs.entries)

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
        window = dialog(self, "自定义数据路径", "705x270")
        fields = []
        for i, title in enumerate(("图片目录", "标签目录", "类别表")):
            row = ctk.CTkFrame(window, fg_color="transparent")
            row.pack(fill="x", padx=16, pady=(10, 0))
            value = tk.StringVar(master=window)
            fields.append(value)
            label(row, title, width=72, anchor="w").pack(side="left")
            entry(row, textvariable=value).pack(side="left", fill="x", expand=True)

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

        button(window, "打开", apply, kind="primary").pack(side="right", padx=16, pady=10)
        window.grab_set()

    def open_path(self, path):
        self._open_project(Project(Path(path)))

    def _open_project(self, project):
        if self.busy or not self.annotation.discard_if_confirmed():
            return

        def finish(dataset):
            self.project = project
            self.duplicates = False
            self.last_location = str(dataset.root)
            self._set_dataset(dataset)
            self.show_page("overview")
            self.notice(f"已打开 {len(dataset.samples):,} 张图片")

        self._scan(project, False, finish)

    def _scan(self, project, duplicates, finish):
        directory = project.state_dir(self.state_root / "projects")
        self.start_job("扫描数据集", lambda progress, stop:
                       scan_dataset(project.source, **project.scan_options(), negatives=load_negatives(directory),
                                    find_duplicates=duplicates, progress=progress, cancelled=stop), finish)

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

    def rescan(self, *, duplicates=None):
        if self.project and not self.busy and self.annotation.discard_if_confirmed():
            if duplicates is not None:
                self.duplicates = duplicates
            self._scan(self.project, self.duplicates, self._set_dataset)

    def show_issue(self, issue):
        if issue.sample_key and self.annotation.focus_sample(issue.sample_key, issue.line):
            self.show_page("annotation")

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

    def _destination(self, suffix):
        root = self.dataset.root
        parent = filedialog.askdirectory(parent=self, title="选择输出目录的上级文件夹", initialdir=str(root.parent))
        if not parent:
            return None
        name = simpledialog.askstring("新建输出目录", "输入新目录的名称", initialvalue=root.name + suffix, parent=self)
        if not name or not name.strip():
            return None
        name = name.strip()
        if name in {".", ".."} or any(char in name for char in '<>:"/\\|?*') or name.endswith("."):
            self.report_error("请输入有效的 Windows 目录名称。")
            return None
        return Path(parent) / name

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
            self._scan(self.project, self.duplicates, self._set_dataset)

    def show_history(self):
        if not self.project:
            self.notice("打开数据集后可查看操作历史。")
            return
        directory = self._state_dir()
        self.start_job("读取操作历史", lambda _progress, _stop: history(directory), self._history_dialog)

    def _history_dialog(self, records):
        window = dialog(self, "操作历史", "790x450")
        listing = Table(window, ("时间", "操作", "完成", "失败", "未处理", "可恢复"), (178, 156, 68, 68, 80, 85))
        listing.pack(fill="both", expand=True, padx=14, pady=14)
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

        button(window, "恢复所选操作", restore, kind="primary", width=122).pack(side="right", padx=14, pady=(0, 12))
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

    def use_model(self, path, purpose):
        if purpose == "training":
            self.pages["training"].set_weights(path)
            self.show_page("training")
        elif purpose == "ai":
            self.pages["ai"].set_model(path)
            self.show_page("ai")

    def show_ai_preview(self, plan):
        if not plan.changes:
            self.notice("没有可写入的候选框，请检查类别映射和所选范围。")
            return
        window = dialog(self, "AI 标注写入预览", "755x475")
        label(window, plan_caption(plan), kind="section").pack(anchor="w", padx=14, pady=12)
        listing = Table(window, ("图片", "原框数", "新框数", "变更"))
        listing.set_rows(preview_rows(plan))
        listing.pack(fill="both", expand=True, padx=14)

        def apply(inplace):
            window.destroy()
            self.apply_batch(plan, inplace=inplace)

        button(window, "导出副本", lambda: apply(False), kind="primary").pack(side="right", padx=14, pady=10)
        button(window, "就地应用", lambda: apply(True), kind="danger").pack(side="right")
        window.grab_set()

    def close(self):
        if self.busy:
            self.notice("请先取消任务或等待任务结束。")
        elif self.annotation.discard_if_confirmed():
            self.destroy()

    def destroy(self):
        self.notifications.close()
        super().destroy()
