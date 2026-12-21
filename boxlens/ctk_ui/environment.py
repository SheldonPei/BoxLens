"""Display local runtime and dependency checks from the startup page."""

from tkinter import ttk

import customtkinter as ctk

from ..environment import ENVIRONMENT_COMPONENTS, check_environment
from .common import COLORS, Table, font, frame, label


STATUS_LABELS = {"ok": "可用", "warning": "注意", "missing": "未安装", "error": "异常", "info": "信息"}
DEVICE_COMPONENTS = ("CUDA", "PyTorch", "NVIDIA GPU", "TorchVision")
DISPLAY_ORDER = DEVICE_COMPONENTS + tuple(name for name in ENVIRONMENT_COMPONENTS if name not in DEVICE_COMPONENTS)


class EnvironmentTable(Table):
    def __init__(self, parent):
        super().__init__(parent, ("组件", "状态", "版本与说明"), (128, 78, 390), height=4)
        self.tree.configure(style="Environment.BoxLens.Treeview")
        self._set_row_height(self._get_widget_scaling())

    def _set_row_height(self, scale):
        ttk.Style(self).configure("Environment.BoxLens.Treeview", rowheight=round(24 * scale))

    def _set_scaling(self, widget_scaling, window_scaling):
        super()._set_scaling(widget_scaling, window_scaling)
        if hasattr(self, "tree"):
            self._set_row_height(widget_scaling)


class EnvironmentPanel(ctk.CTkFrame):
    def __init__(self, parent, host):
        super().__init__(parent, width=1, height=1, fg_color=COLORS["panel"], corner_radius=9,
                         border_width=1, border_color=COLORS["line"])
        self.host = host
        self.job = self.poll_id = None
        self.results = {}

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)
        heading = frame(self)
        heading.grid(row=0, column=0, sticky="ew", padx=13, pady=(7, 4))
        label(heading, "环境检测", kind="section").pack(side="left")
        self.status = label(heading, "尚未检测", kind="caption", anchor="e")
        self.status.pack(side="right")
        self.table = EnvironmentTable(self)
        self.table.tree.column("0", stretch=False)
        self.table.tree.column("2", stretch=True)
        self.table.tree.bind("<<TreeviewSelect>>", self._show_detail)
        self.table.grid(row=1, column=0, sticky="nsew", padx=12, pady=(0, 9))
        self.detail = ctk.CTkTextbox(self, height=44, wrap="word", fg_color=COLORS["panel"],
                                     border_color=COLORS["line"], border_width=1,
                                     text_color=COLORS["text"], font=font(12), state="disabled")
        self.table.set_rows(((name, "待检测", "") for name in DISPLAY_ORDER), DISPLAY_ORDER)

    def run(self, control):
        def complete(rows):
            if self.winfo_exists():
                self._end_job(control)
                self._show_results(rows)

        def work(progress, cancelled):
            return check_environment(progress=progress, cancelled=cancelled)

        if self.host.start_job("环境检测", work, complete, blocking=False):
            self.job = self.host.jobs.current
            self.status.configure(text="正在检查当前环境…")
            control.configure(state="disabled")
            self.poll_id = self.after(80, self._poll_job, control)
        else:
            self.status.configure(text="另一个任务正在运行，结束后可重新检测。")

    def _show_results(self, rows):
        selected = next(iter(self.table.selected_keys()), None)
        self.results = {item.name: item for item in rows}
        names = tuple(name for name in DISPLAY_ORDER if name in self.results)
        self.detail.grid_remove()
        self.table.set_rows((
            (name, STATUS_LABELS[self.results[name].status], " · ".join(self.results[name].detail.splitlines()))
            for name in names
        ), names)
        needs_attention = sum(item.status in {"warning", "missing", "error"} for item in rows)
        summary = f"已检查 {len(rows)} 项"
        if needs_attention:
            summary += f" · {needs_attention} 项需要留意"
        self.status.configure(text=summary)
        if selected in self.results:
            self.table.select(selected)
            self._show_detail()

    def _poll_job(self, control):
        self.poll_id = None
        if self.host.jobs.current is self.job:
            self.poll_id = self.after(80, self._poll_job, control)
        else:
            cancelled = self.job[-1].is_set()
            self._end_job(control)
            self.status.configure(text="检测已取消。" if cancelled else "检测未完成，请重新检测。")

    def _end_job(self, control):
        if self.poll_id is not None:
            self.after_cancel(self.poll_id)
            self.poll_id = None
        self.job = None
        control.configure(state="normal")

    def _show_detail(self, _event=None):
        item = self.results.get(next(iter(self.table.selected_keys()), None))
        if item is None:
            self.detail.grid_remove()
            return
        self.detail.configure(state="normal")
        self.detail.delete("1.0", "end")
        self.detail.insert("1.0", item.detail)
        self.detail.configure(state="disabled")
        self.detail.grid(row=2, column=0, sticky="ew", padx=12, pady=(0, 9))

    def destroy(self):
        if self.poll_id is not None:
            self.after_cancel(self.poll_id)
        if self.job is not None and self.host.jobs.current is self.job:
            self.job[-1].set()
        super().destroy()
