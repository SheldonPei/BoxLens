"""GitHub Release updates and a catalog of public model attachments."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import tkinter as tk
from tkinter import filedialog
import webbrowser

import customtkinter as ctk

from .. import __version__
from ..github import DEFAULT_UPDATE_REPOSITORY, GitHubError, check_update, download_model, list_models, parse_repository
from .common import COLORS, Table, button, card, check, entry, label


class UpdatesPanel(ctk.CTkFrame):
    def __init__(self, parent, host):
        super().__init__(parent, fg_color="transparent")
        self.host = host
        self.release_url = None
        self._request = None
        self.repository_value = tk.StringVar(self, value=host.settings.get("update_repository", DEFAULT_UPDATE_REPOSITORY))
        self.preview_value = tk.BooleanVar(self, value=host.settings.get("include_prereleases", False))
        self.grid_columnconfigure(0, weight=1)

        content = card(self)
        content.grid(row=0, column=0, sticky="ew", padx=8, pady=8)
        content.grid_columnconfigure(0, weight=1)
        label(content, "BoxLens 框镜", kind="section").grid(row=0, column=0, sticky="w", padx=16, pady=(14, 0))
        label(content, f"当前版本  {__version__}", kind="muted").grid(row=1, column=0, sticky="w", padx=16)
        label(content, "GitHub 更新仓库").grid(row=2, column=0, sticky="w", padx=16, pady=(14, 3))
        self.repository = entry(content, textvariable=self.repository_value, fg_color=COLORS["subtle"])
        self.repository.grid(row=3, column=0, sticky="ew", padx=16)
        self.repository.bind("<Return>", lambda _: self.check())
        self.preview = check(content, "包含预发行版本", variable=self.preview_value,
                             onvalue=True, offvalue=False, command=self._channel_changed,
                             checkbox_width=18, checkbox_height=18, border_width=1)
        self.preview.grid(row=4, column=0, sticky="w", padx=16, pady=12)

        actions = ctk.CTkFrame(content, fg_color="transparent")
        actions.grid(row=5, column=0, sticky="w", padx=16)
        self.check_button = button(actions, "检查更新", self.check, kind="primary", width=96)
        self.check_button.pack(side="left")
        self.open_button = button(actions, "打开 Release 下载页", self.open_release, width=146)
        self.open_button.pack(side="left", padx=(8, 0))
        self.status = label(content, kind="muted", justify="left", anchor="w", wraplength=500)
        self.status.grid(row=6, column=0, sticky="ew", padx=16, pady=(8, 14))
        self._repository_trace = self.repository_value.trace_add("write", self._reset)
        self._reset()

    def destroy(self):
        self.repository_value.trace_remove("write", self._repository_trace)
        super().destroy()

    def _channel_changed(self):
        self.host.settings["include_prereleases"] = self.preview_value.get()
        self.host.save_settings()
        self._reset()

    def _reset(self, *_):
        self._request = None
        self.release_url = None
        self.open_button.configure(state="disabled")
        self.status.configure(text="")

    def check(self):
        try:
            repository = parse_repository(self.repository_value.get().strip() or DEFAULT_UPDATE_REPOSITORY)
        except ValueError as error:
            self.host.report_error(str(error))
            return
        if repository != self.repository_value.get():
            self.repository_value.set(repository)
        self.host.settings["update_repository"] = repository
        self.host.save_settings()
        preview = self.preview_value.get()
        previous_request = self._request
        request = self._request = object()

        def work(progress, cancelled):
            try:
                return check_update(repository, include_prereleases=preview, progress=progress, cancelled=cancelled)
            except GitHubError as error:
                return error

        def show(result):
            if not self.winfo_exists() or self._request is not request:
                return
            if isinstance(result, GitHubError):
                self._reset()
                self.status.configure(text=str(result))
                return
            self.release_url = result.url
            self.open_button.configure(state="normal")
            message = (f"发现新版本 {result.tag}，可前往 Release 页面下载。" if result.newer else
                       f"当前版本已是最新。此通道的最新 Release 为 {result.tag}。")
            self.status.configure(text=message)

        if not self.host.start_job("检查 GitHub 更新", work, show):
            self._request = previous_request

    def open_release(self):
        if not self.release_url:
            return
        try:
            if webbrowser.open(self.release_url):
                return
        except (OSError, webbrowser.Error):
            pass
        self.host.report_error(f"浏览器无法打开此下载页：{self.release_url}")


class ModelCatalogPage(ctk.CTkFrame):
    def __init__(self, parent, host):
        super().__init__(parent, fg_color="transparent")
        self.host = host
        self.assets = ()
        self._request = None
        self.repository_value = tk.StringVar(self)
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)

        label(self, "模型目录", kind="title").grid(row=0, column=0, sticky="w", pady=(0, 12))
        controls = card(self)
        controls.grid(row=1, column=0, sticky="ew", pady=(0, 10))
        controls.grid_columnconfigure(0, weight=1)
        label(controls, "公开模型仓库", kind="section").grid(row=0, column=0, columnspan=2, sticky="w",
                                                            padx=16, pady=(14, 4))
        self.repository = entry(controls, textvariable=self.repository_value, fg_color=COLORS["subtle"])
        self.repository.grid(row=1, column=0, sticky="ew", padx=(16, 8))
        self.repository.bind("<Return>", lambda _: self.refresh())
        self.repository.bind("<FocusOut>", self._save_repository, add="+")
        self.fetch_button = button(controls, "读取 Releases", self.refresh, kind="primary", width=106)
        self.fetch_button.grid(row=1, column=1, padx=(0, 16))
        label(controls, "填写你信任的 GitHub 发布者的用户名/仓库名，或粘贴仓库主页网址。",
              kind="muted").grid(row=2, column=0, columnspan=2, sticky="w", padx=16, pady=(5, 11))

        listing = card(self)
        listing.grid(row=2, column=0, sticky="nsew")
        listing.grid_columnconfigure(0, weight=1)
        listing.grid_rowconfigure(1, weight=1)
        self.status = label(listing, kind="muted", justify="left", anchor="w", wraplength=560)
        self.status.grid(row=0, column=0, sticky="ew", padx=16, pady=(9, 6))
        self.view = Table(listing, ("模型附件", "版本", "大小", "完整性校验"), widths=(250, 115, 100, 110))
        self.view.grid(row=1, column=0, sticky="nsew", padx=12, pady=(0, 8))
        self.view.tree.bind("<<TreeviewSelect>>", self._buttons, add="+")
        self.empty = label(listing, "暂无模型附件", kind="muted")

        actions = ctk.CTkFrame(listing, fg_color="transparent")
        actions.grid(row=2, column=0, sticky="ew", padx=16, pady=(2, 12))
        self.download_button = button(actions, "下载到…", self.download, kind="primary", width=92)
        self.ai_button = button(actions, "用于 AI 标注", lambda: self.use("ai"), width=104)
        self.training_button = button(actions, "用于训练", lambda: self.use("training"), width=92)
        for widget in (self.download_button, self.ai_button, self.training_button):
            widget.pack(side="left", padx=(0, 8))
        self.local_status = label(actions, kind="caption")
        self.local_status.pack(side="left", padx=(4, 0))
        self._repository_trace = self.repository_value.trace_add("write", self._clear)
        self.sync_repository()
        self._clear()

    def destroy(self):
        self.repository_value.trace_remove("write", self._repository_trace)
        super().destroy()

    def sync_repository(self):
        value = str(self.host.settings.get("model_repository", ""))
        if value != self.repository_value.get():
            self.repository_value.set(value)
        self._buttons()

    def _save_repository(self, *_):
        value = self.repository_value.get().strip()
        try:
            repository = parse_repository(value) if value else ""
        except ValueError:
            return
        if repository != self.host.settings.get("model_repository", ""):
            self.host.settings["model_repository"] = repository
            self.host.save_settings()

    def _clear(self, *_):
        self._request = None
        self.assets = ()
        self.view.set_rows(())
        self.empty.place(in_=self.view, relx=0.5, rely=0.52, anchor="center")
        configured = bool(self.repository_value.get().strip())
        self.fetch_button.configure(state="normal" if configured else "disabled")
        self.status.configure(text="从 Releases 读取此仓库的 PT 和 ONNX 附件。" if configured else "填写公开仓库后读取 Releases。")
        self._buttons()

    def refresh(self):
        try:
            repository = parse_repository(self.repository_value.get())
        except ValueError as error:
            self.host.report_error(str(error))
            return
        if repository != self.repository_value.get():
            self.repository_value.set(repository)
        self._save_repository()
        previous_request = self._request
        request = self._request = object()

        def work(progress, cancelled):
            try:
                return list_models(repository, progress=progress, cancelled=cancelled)
            except GitHubError as error:
                return error

        def show(result):
            if not self.winfo_exists() or self._request is not request:
                return
            if isinstance(result, GitHubError):
                self.status.configure(text=str(result))
                return
            self.assets = result
            self.view.set_rows((item.name, item.tag, _size(item.size), "SHA-256" if item.digest else "文件大小")
                               for item in result)
            if result:
                self.empty.place_forget()
                self.view.select(0)
            else:
                self.empty.place(in_=self.view, relx=0.5, rely=0.52, anchor="center")
            self.status.configure(text=f"{repository} · {len(result)} 个模型附件")
            self._buttons()

        if not self.host.start_job("读取 GitHub 模型目录", work, show):
            self._request = previous_request

    def _selected(self):
        selected = self.view.selected_keys()
        if selected and 0 <= selected[0] < len(self.assets):
            return self.assets[selected[0]]
        return None

    @staticmethod
    def _receipt_key(item):
        identity = [item.repository.lower(), item.asset_id, item.updated, item.digest, item.size]
        return hashlib.sha256(json.dumps(identity).encode()).hexdigest()

    def _local_path(self, item):
        if item is None:
            return None
        receipts = self.host.settings.get("model_downloads", {})
        saved = receipts.get(self._receipt_key(item)) if isinstance(receipts, dict) else None
        if saved:
            try:
                name, mtime = saved
                path = Path(name)
                metadata = path.stat()
                if path.is_file() and path.name == item.name and metadata.st_size == item.size and metadata.st_mtime_ns == mtime:
                    return path
            except (ValueError, TypeError, OSError):
                pass
        return None

    def _buttons(self, *_):
        item = self._selected()
        local = self._local_path(item)
        trainable = local is not None and local.suffix.lower() == ".pt"
        self.download_button.configure(state="normal" if item else "disabled")
        self.ai_button.configure(state="normal" if local else "disabled")
        self.training_button.configure(state="normal" if trainable else "disabled")
        hint = ""
        if local:
            hint = "已在本地保存" if trainable else "已在本地保存 · ONNX 用于 AI 标注"
        elif item:
            hint = "下载所选模型后即可使用。"
        self.local_status.configure(text=hint)

    def download(self):
        item = self._selected()
        if item is None:
            return
        last_dir = self.host.settings.get("model_directory", str(Path.home() / "Downloads"))
        folder = filedialog.askdirectory(parent=self, title="选择模型保存目录", initialdir=last_dir, mustexist=True)
        if not folder:
            return
        self.host.settings["model_directory"] = folder
        self.host.save_settings()

        def work(progress, cancelled):
            return download_model(item, folder, progress=progress, cancelled=cancelled)

        def saved(path):
            receipts = self.host.settings.get("model_downloads")
            if not isinstance(receipts, dict):
                receipts = self.host.settings["model_downloads"] = {}
            receipts[self._receipt_key(item)] = [str(path), path.stat().st_mtime_ns]
            self.host.save_settings()
            if self.winfo_exists():
                self._buttons()
                if self._selected() == item:
                    self.status.configure(text=f"模型已保存到 {path}")
            self.host.notice(f"已下载 {item.name}")

        self.host.start_job("下载模型", work, saved, notify=True, blocking=False)

    def use(self, purpose):
        local = self._local_path(self._selected())
        if local is None:
            self._buttons()
            self.host.report_error("模型文件已移动或发生变化，请重新下载。")
        elif purpose == "ai" or local.suffix.lower() == ".pt":
            self.host.use_model(local, purpose)


def _size(value):
    if value >= 1024 ** 2:
        return f"{value / 1024 ** 2:.1f} MiB"
    if value >= 1024:
        return f"{value / 1024:.1f} KiB"
    return f"{value} B"
