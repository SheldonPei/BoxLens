"""Configure, monitor and reuse a local YOLO training run."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, fields
from pathlib import Path
from queue import Empty, SimpleQueue
from threading import Event
import tkinter as tk
from tkinter import filedialog

import customtkinter as ctk

from ..data import Cancelled
from ..training import (
    OPTIMIZERS, TrainingOptions, export_onnx, find_training_yaml, list_training_runs, resume_options, train_detector,
)
from .common import (
    COLORS, NumberEntry, Page, Table, button, card, check, color, combo, dialog, entry, font, frame, label,
    open_local_path, segmented,
)


@dataclass(frozen=True)
class _Number:
    label: str
    minimum: int | float
    maximum: int | float
    step: int | float = 1
    decimals: int | None = None


_BASIC = {
    "epochs": _Number("训练轮数", 1, 10_000),
    "imgsz": _Number("输入尺寸（像素）", 32, 4096, 32),
    "batch": _Number("批次大小", 1, 4096),
}
_OPTIMIZATION = {
    "lr0": _Number("初始学习率", .000001, 1., .001, 6),
    "lrf": _Number("最终学习率比例", .000001, 1., .01, 6),
    "momentum": _Number("动量", 0., .99999, .01, 5),
    "weight_decay": _Number("权重衰减", 0., 1., .0001, 6),
}
_WORKERS = {
    "patience": _Number("早停等待轮数（0 为关闭）", 0, 10_000),
    "workers": _Number("数据读取进程数", 0, 32),
    "seed": _Number("随机种子", 0, 2**31 - 1),
}
_AUGMENTATION = {
    "hsv_h": _Number("色相", 0., 1., .01, 3),
    "hsv_s": _Number("饱和度", 0., 1., .05, 3),
    "hsv_v": _Number("明度", 0., 1., .05, 3),
    "degrees": _Number("旋转（度）", 0., 180., 1., 1),
    "translate": _Number("平移", 0., 1., .05, 3),
    "scale": _Number("缩放", 0., 1., .05, 3),
    "fliplr": _Number("水平翻转", 0., 1., .05, 3),
    "flipud": _Number("垂直翻转", 0., 1., .05, 3),
    "mosaic": _Number("拼图增强", 0., 1., .05, 3),
    "mixup": _Number("混合增强", 0., 1., .05, 3),
}
_NUMBERS = {**_BASIC, **_OPTIMIZATION, **_WORKERS, **_AUGMENTATION}
_DEFAULTS = {field.name: field.default for field in fields(TrainingOptions)}
_DEVICES = {"自动（优先 NVIDIA GPU）": "auto", "CPU": "cpu", "NVIDIA GPU（CUDA）": "gpu"}
_OPTIMIZERS = {"自动" if name == "auto" else name: name for name in OPTIMIZERS}
_TABS = ("基础设置", "高级设置")


class _TrainingLog(ctk.CTkFrame):
    def __init__(self, parent):
        super().__init__(parent, fg_color=COLORS["subtle"], corner_radius=7)
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self.text = tk.Text(self, height=5, width=19, font=(font()[0], 9), wrap="word", padx=6, pady=7,
                            borderwidth=0, highlightthickness=0, state="disabled")
        self.text.grid(row=0, column=0, sticky="nsew", padx=(6, 0), pady=5)
        scroll = ctk.CTkScrollbar(self, width=10, command=self.text.yview, button_color=COLORS["line"],
                                   button_hover_color=COLORS["muted"])
        scroll.grid(row=0, column=1, sticky="ns", padx=(0, 4), pady=5)
        self.text.configure(yscrollcommand=scroll.set)
        self._apply_colors()

    def _apply_colors(self):
        self.text.configure(background=color("subtle"), foreground=color("text"),
                            selectbackground=color("selected"), selectforeground=color("text"))
        self.text.tag_configure("placeholder", foreground=color("muted"))

    def _set_appearance_mode(self, mode_string):
        super()._set_appearance_mode(mode_string)
        self._apply_colors()


class _Monitor(ctk.CTkFrame):
    def __init__(self, parent, page, *, floating):
        super().__init__(parent, fg_color=COLORS["panel"], corner_radius=9, width=296,
                         border_width=1, border_color=COLORS["line"])
        self.grid_propagate(False)
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(6, weight=1)

        heading = frame(self)
        heading.grid(row=0, column=0, sticky="ew", padx=14, pady=(10, 4))
        heading.grid_columnconfigure(0, weight=1)
        label(heading, "运行监控", kind="section").grid(row=0, column=0, sticky="w")
        target = "docked" if floating else "floating"
        button(heading, "停靠" if floating else "浮动", lambda: page._show_monitor(target),
               kind="flat", width=46, height=29).grid(row=0, column=1, padx=(6, 1))
        button(heading, "隐藏", lambda: page._show_monitor("hidden"), kind="flat", width=46, height=29).grid(row=0, column=2)

        label(self, textvariable=page._status, kind="caption", anchor="w", justify="left", wraplength=236,
              text_color=COLORS["primary"]).grid(row=1, column=0, sticky="ew", padx=14, pady=(2, 9))

        figures = frame(self)
        figures.grid(row=2, column=0, sticky="ew", padx=14)
        figures.grid_columnconfigure(0, weight=1)
        label(figures, "训练轮次", kind="field").grid(row=0, column=0, sticky="w")
        self.epoch_counter = label(figures, textvariable=page._counter, kind="metric")
        self.epoch_counter.grid(row=1, column=0, sticky="w")
        label(figures, textvariable=page._percentage, kind="muted").grid(row=1, column=1, sticky="se")
        self.progress = ctk.CTkProgressBar(self, height=6, corner_radius=3, progress_color=COLORS["primary"],
                                           fg_color=COLORS["line"])
        self.progress.grid(row=3, column=0, sticky="ew", padx=14, pady=(7, 12))
        frame(self, height=1, fg_color=COLORS["line"]).grid(row=4, column=0, sticky="ew", padx=14)

        label(self, "训练日志", kind="field").grid(row=5, column=0, sticky="w", padx=14, pady=(9, 5))
        activity = _TrainingLog(self)
        activity.grid(row=6, column=0, sticky="nsew", padx=14, pady=(0, 12))
        self.activity = activity.text

        artifacts = frame(self)
        artifacts.grid(row=7, column=0, sticky="ew", padx=14, pady=(0, 14))
        artifacts.grid_columnconfigure((0, 1), weight=1, uniform="artifacts")
        self.open_output = button(artifacts, "打开输出目录", lambda: page._open(page._run_dir))
        self.open_output.grid(row=0, column=0, sticky="ew", padx=(0, 4))
        self.open_metrics = button(artifacts, "查看指标 CSV", lambda: page._open(page._metrics_path))
        self.open_metrics.grid(row=0, column=1, sticky="ew", padx=(4, 0))
        self.use_best = button(artifacts, "用于 AI 标注", page._use_best)
        self.use_best.grid(row=1, column=0, sticky="ew", padx=(0, 4), pady=(8, 0))
        self.evaluate_best = button(artifacts, "跑测试集  →", page._evaluate_best)
        self.evaluate_best.grid(row=1, column=1, sticky="ew", padx=(4, 0), pady=(8, 0))
        self.export_model = button(artifacts, "导出 ONNX…", lambda: page._export_model(page._best_path))
        self.export_model.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(8, 0))


class TrainingPage(Page):
    def __init__(self, parent, host):
        super().__init__(parent, "模型训练", "使用本地数据与权重训练 YOLO 检测模型。")
        self.host = host
        self.controls = {}
        self._path_values = {}
        self._browse_buttons = []
        self._suggested = None
        self._stop = None
        self._progress_updates = SimpleQueue()
        self._poll_id = None
        self._run_dir = self._metrics_path = self._best_path = None
        self._run_data = None
        self._epochs_done = self._epochs_total = 0
        self._messages = deque(maxlen=300)
        self._status = tk.StringVar(self, value="等待开始训练")
        self._counter = tk.StringVar(self, value="0 / —")
        self._percentage = tk.StringVar(self, value="—")
        self._monitor_mode = "docked"
        self._monitors = {}
        self._monitor = self._floating = None

        self.body.grid_columnconfigure(0, weight=1)
        self.body.grid_rowconfigure(0, weight=1)
        self.panel_button = button(self.header, "显示进度", lambda: self._show_monitor("docked"))
        self.panel_button.grid(row=0, column=0, padx=(0, 8))
        self.panel_button.grid_remove()
        self.cancel_button = button(self.header, "取消训练", self.cancel_training)
        self.cancel_button.grid(row=0, column=1, padx=(0, 8))
        self.cancel_button.grid_remove()
        self.run_button = button(self.header, "开始训练", self._start, kind="primary", width=100)
        self.run_button.grid(row=0, column=2)
        self.history_button = button(self.header, "训练历史…", self._show_history, width=94)
        self.history_button.grid(row=0, column=3, padx=(8, 0))

        form = card(self.body)
        form.grid(row=0, column=0, sticky="nsew")
        form.grid_columnconfigure(0, weight=1)
        form.grid_rowconfigure(2, weight=1)
        form_header = frame(form)
        form_header.grid(row=0, column=0, sticky="ew", padx=16, pady=(10, 9))
        label(form_header, "训练配置", kind="section").pack(side="left")
        self.tabs = segmented(form_header, _TABS, self._show_tab)
        self.tabs.pack(side="right")
        frame(form, height=1, fg_color=COLORS["line"]).grid(row=1, column=0, sticky="ew", padx=16)
        self._forms = {}
        for name in _TABS:
            section = ctk.CTkScrollableFrame(form, fg_color="transparent", corner_radius=0,
                                             scrollbar_button_color=COLORS["line"], scrollbar_button_hover_color=COLORS["muted"])
            section.grid(row=2, column=0, sticky="nsew", padx=(5, 5), pady=(0, 6))
            section.grid_columnconfigure(0, weight=1)
            self._forms[name] = section
        self._build_basic(self._forms[_TABS[0]])
        self._build_advanced(self._forms[_TABS[1]])
        self.tabs.set(_TABS[0])
        self._show_tab(_TABS[0])
        self._show_monitor("docked")
        self._update_actions()

    @staticmethod
    def _group(parent, title, row):
        group = frame(parent)
        group.grid(row=row, column=0, sticky="ew", pady=(0, 4))
        group.grid_columnconfigure((0, 1), weight=1, uniform="fields")
        label(group, title, kind="section", anchor="w").grid(row=0, column=0, columnspan=2, sticky="ew",
                                                               padx=12, pady=(11, 9))
        return group

    def _build_basic(self, parent):
        paths = self._group(parent, "训练文件", 0)
        path_fields = frame(paths)
        path_fields.grid(row=1, column=0, columnspan=2, sticky="ew", padx=12)
        path_fields.grid_columnconfigure(1, weight=1)
        self.data_path = self._path_control(path_fields, 0, "data", "数据配置 (YAML)")
        self.model_file = self._path_control(path_fields, 1, "weights", "初始权重 (PT)")
        self.output_path = self._path_control(path_fields, 2, "output", "输出目录")
        frame(paths, height=1, fg_color=COLORS["line"]).grid(row=2, column=0, columnspan=2, sticky="ew", padx=12, pady=(7, 0))

        parameters = self._group(parent, "运行参数", 1)
        self._choice(parameters, 1, 0, "device", "计算设备", _DEVICES)
        self._numeric_grid(parameters, _BASIC, row=1, offset=1)

    def _build_advanced(self, parent):
        optimization = self._group(parent, "优化与复现", 0)
        self._choice(optimization, 1, 0, "optimizer", "优化器", _OPTIMIZERS, self._update_optimizer)
        label(optimization, "指定优化器后可调整初始学习率和动量。", kind="caption", justify="left",
              wraplength=165).grid(row=1, column=1, sticky="w", padx=(6, 16), pady=(15, 8))
        self._numeric_grid(optimization, {**_OPTIMIZATION, **_WORKERS}, row=2)
        plots = check(optimization, "生成训练曲线和验证图表", height=24,
                      checkbox_width=18, checkbox_height=18, border_width=1, corner_radius=4)
        if _DEFAULTS["plots"]:
            plots.select()
        plots.grid(row=6, column=0, columnspan=2, sticky="w", padx=16, pady=(2, 14))
        self.controls["plots"] = plots
        self._update_optimizer()

        augmentation = self._group(parent, "数据增强", 1)
        self._numeric_grid(augmentation, _AUGMENTATION, row=1)

    def _show_tab(self, name):
        for tab, frame in self._forms.items():
            if tab == name:
                frame.grid()
            else:
                frame.grid_remove()

    @staticmethod
    def _field(parent, row, column, title):
        cell = frame(parent)
        padding = (12, 6) if column == 0 else (6, 12)
        cell.grid(row=row, column=column, sticky="new", padx=padding, pady=(0, 9))
        cell.grid_columnconfigure(0, weight=1)
        label(cell, title, kind="field", anchor="w").grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 4))
        return cell

    def _path_control(self, parent, row, key, title):
        label(parent, title, kind="field", anchor="w").grid(row=row, column=0, sticky="w", padx=(0, 10), pady=(0, 8))
        value = tk.StringVar(self)
        self._path_values[key] = value
        control = entry(parent, textvariable=value, width=1)
        control.grid(row=row, column=1, sticky="ew", pady=(0, 8))
        browse = button(parent, "浏览…", lambda: self._choose_path(key), width=68)
        browse.grid(row=row, column=2, padx=(8, 0), pady=(0, 8))
        self._browse_buttons.append(browse)
        value.trace_add("write", lambda *_: self._update_actions())
        return control

    def _choice(self, parent, row, column, key, title, choices, command=None):
        cell = self._field(parent, row, column, title)
        control = combo(cell, choices, command=command, width=1)
        control.set(next(name for name, value in choices.items() if value == _DEFAULTS[key]))
        control.grid(row=1, column=0, sticky="ew")
        self.controls[key] = control

    def _numeric_grid(self, parent, specs, *, row, offset=0):
        for index, (key, spec) in enumerate(specs.items(), offset):
            cell = self._field(parent, row + index // 2, index % 2, spec.label)
            control = NumberEntry(cell, _DEFAULTS[key], minimum=spec.minimum, maximum=spec.maximum,
                                  step=spec.step, decimals=spec.decimals, width=1)
            control.grid(row=1, column=0, sticky="ew")
            self.controls[key] = control

    def _number(self, key):
        try:
            value = self.controls[key].value()
        except ValueError as error:
            raise ValueError(f"{_NUMBERS[key].label} · {error}") from error
        if key == "imgsz" and value % 32:
            raise ValueError("输入尺寸应为 32 的倍数。")
        return value

    def _update_optimizer(self, _=None):
        manual = _OPTIMIZERS[self.controls["optimizer"].get()] != "auto" and self._stop is None
        for key in ("lr0", "momentum"):
            self.controls[key].configure(state="normal" if manual else "disabled",
                                         text_color=COLORS["text" if manual else "muted"],
                                         fg_color=COLORS["panel" if manual else "subtle"])

    def _choose_path(self, key):
        title, types = {
            "data": ("选择 YOLO 数据集配置", [("YOLO 数据配置", ("*.yaml", "*.yml"))]),
            "weights": ("选择训练权重", [("Ultralytics 权重", "*.pt")]),
            "output": ("选择训练输出目录", []),
        }[key]
        previous = self._path_values[key].get().strip()
        initial = Path(previous).expanduser() if previous else Path.home() / "Documents"
        if initial.is_file():
            initial = initial.parent
        options = dict(parent=self, title=title, initialdir=str(initial if initial.is_dir() else Path.home()))
        chosen = filedialog.askopenfilename(**options, filetypes=types) if types else filedialog.askdirectory(**options)
        if chosen:
            self._path_values[key].set(chosen)

    def set_dataset(self, dataset):
        previous, self._suggested = self._suggested, find_training_yaml(dataset)
        existing = self.data_path.get().strip()
        if not existing or (previous is not None and existing == str(previous)):
            self.set_data_yaml(self._suggested)

    def set_weights(self, path):
        self._path_values["weights"].set(str(path) if path else "")

    def set_data_yaml(self, path):
        self._path_values["data"].set(str(path) if path else "")

    def _update_actions(self):
        ready = self._stop is None and len(self._path_values) == 3 and all(
            value.get().strip() for value in self._path_values.values()
        )
        self.run_button.configure(state="normal" if ready else "disabled")

    def _set_inputs_enabled(self, enabled):
        state = "normal" if enabled else "disabled"
        for control in (self.data_path, self.model_file, self.output_path, *self._browse_buttons):
            control.configure(state=state)
        for control in self.controls.values():
            editable = "readonly" if isinstance(control, ctk.CTkComboBox) else "normal"
            control.configure(state=editable if enabled else "disabled")
        self._update_optimizer()
        self._update_actions()

    def _read_options(self):
        optimizer = _OPTIMIZERS[self.controls["optimizer"].get()]
        overrides = {key: self._number(key) for key in _NUMBERS
                     if optimizer != "auto" or key not in ("lr0", "momentum")}
        return TrainingOptions(
            **{key: Path(value.get().strip()).expanduser() for key, value in self._path_values.items()},
            device=_DEVICES[self.controls["device"].get()], optimizer=optimizer,
            plots=bool(self.controls["plots"].get()), **overrides,
        )

    def _start(self):
        if self.run_button.cget("state") == "disabled":
            return
        if self.host.busy:
            self.host.notice("另一个任务正在运行。可在任务中心查看进度或取消。")
            return
        try:
            options = self._read_options()
        except (ValueError, RuntimeError) as error:
            self.host.report_error(str(error))
            return
        self._start_training(options)

    def _start_training(self, options):
        if not self.host.confirm_checkpoint(options.weights):
            return

        stop = Event()
        updates = SimpleQueue()
        self._stop, self._progress_updates = stop, updates
        self._run_dir = self._metrics_path = self._best_path = None
        self._run_data = options.data
        self._update_artifacts()
        self._set_inputs_enabled(False)
        self.cancel_button.configure(state="normal")
        self.cancel_button.grid()
        self._messages.clear()
        self._write_activity()
        self._show_progress(0, options.epochs)
        self._status.set("正在恢复训练" if options.resume_run else "正在启动训练")

        def work(progress, cancelled):
            def update(done, total, message):
                updates.put((done, total, message))
                progress(done, total, message)

            try:
                return train_detector(options, progress=update, cancelled=lambda: stop.is_set() or cancelled())
            except Exception as error:
                return error

        title = "断点续训" if options.resume_run else "训练目标检测模型"
        if self.host.start_job(title, work, self._finish, notify=True, blocking=False):
            if self._stop is not None:
                self._poll_id = self.after(65, self._poll_progress)
        else:
            self._reset_controls()
            self._status.set("另一个任务正在运行")

    def cancel_training(self):
        if self._stop is not None:
            self._stop.set()
            self.cancel_button.configure(state="disabled")
            self._status.set("正在取消训练…")
            cancel_job = getattr(self.host, "cancel_job", None)
            if cancel_job is not None:
                cancel_job()

    def _reset_controls(self):
        self._stop = None
        self.cancel_button.grid_remove()
        self._set_inputs_enabled(True)
        if self._poll_id is not None:
            self.after_cancel(self._poll_id)
            self._poll_id = None

    def _poll_progress(self):
        self._poll_id = None
        self._drain_progress()
        if self._stop is not None:
            self._poll_id = self.after(65, self._poll_progress)

    def _drain_progress(self):
        while True:
            try:
                done, total, message = self._progress_updates.get_nowait()
            except Empty:
                return
            self._show_progress(done, total)
            if self._stop is not None and not self._stop.is_set():
                self._status.set(message)
            self._append_log(message)

    def _show_progress(self, done, total):
        self._epochs_done, self._epochs_total = done, total
        ratio = min(1, max(0, done / total)) if total else 0
        self._counter.set(f"{done:,} / {total:,}" if total else f"{done:,} / —")
        self._percentage.set(f"{ratio:.0%}" if total else "—")
        if self._monitor is not None:
            self._monitor.progress.set(ratio)

    def _append_log(self, message):
        first = not self._messages
        removed_lines = self._messages[0].count("\n") + 1 if len(self._messages) == self._messages.maxlen else 0
        self._messages.append(message)
        if self._monitor is None:
            return
        activity = self._monitor.activity
        follow = activity.yview()[1] >= 0.99
        activity.configure(state="normal")
        if first:
            activity.delete("1.0", "end")
        elif removed_lines:
            activity.delete("1.0", f"{removed_lines + 1}.0")
        activity.insert("end - 1 char", message if first else "\n" + message)
        if follow:
            activity.see("end")
        activity.configure(state="disabled")

    def _write_activity(self):
        if self._monitor is None:
            return
        activity = self._monitor.activity
        activity.configure(state="normal")
        activity.delete("1.0", "end")
        if self._messages:
            activity.insert("end", "\n".join(self._messages))
        else:
            activity.insert("end", "训练开始后将在这里显示验证指标。", "placeholder")
        activity.see("end")
        activity.configure(state="disabled")

    def _finish(self, value):
        self._drain_progress()
        self._reset_controls()
        self._run_dir = getattr(value, "directory", None)
        if isinstance(value, Cancelled):
            self._status.set("训练已取消")
            self.host.notice("训练已取消。")
        elif isinstance(value, Exception):
            self._status.set("训练未完成")
            self._append_log(str(value))
            self.host.report_error(str(value))
        else:
            self._metrics_path, self._best_path = value.metrics, value.best or value.last
            self._show_progress(value.epochs_completed, self._epochs_total)
            self._status.set(f"训练完成 · {value.epochs_completed:,} 轮")
            for name, path in (("最佳权重", value.best), ("最终权重", value.last), ("验证指标", value.metrics)):
                if path is not None:
                    self._append_log(f"{name}  ·  {path.relative_to(value.directory)}")
            self.host.notice(f"训练完成 · {value.directory}")
        self._update_artifacts()

    def _show_monitor(self, mode):
        if self._floating is not None:
            self._floating.withdraw()
        docked = self._monitors.get("docked")
        if docked is not None:
            docked.grid_remove()
        self._monitor_mode = mode
        if mode == "hidden":
            self._monitor = None
            self.panel_button.grid()
            return
        self.panel_button.grid_remove()
        if mode == "floating":
            if self._floating is None:
                self._floating = ctk.CTkToplevel(self, fg_color=COLORS["base"])
                self._floating.title("BoxLens · 训练进度与结果")
                self._floating.geometry("400x530")
                self._floating.minsize(310, 340)
                self._floating.protocol("WM_DELETE_WINDOW", lambda: self._show_monitor("docked"))
                monitor = self._monitors[mode] = _Monitor(self._floating, self, floating=True)
                monitor.pack(fill="both", expand=True, padx=12, pady=12)
            else:
                self._floating.deiconify()
            self._floating.lift()
        else:
            if docked is None:
                docked = self._monitors[mode] = _Monitor(self.body, self, floating=False)
            docked.grid(row=0, column=1, sticky="nsew", padx=(12, 0))
        self._monitor = self._monitors[mode]
        self._show_progress(self._epochs_done, self._epochs_total)
        self._write_activity()
        self._update_artifacts()

    def reset_layout(self):
        if self._monitor_mode != "docked":
            self._show_monitor("docked")

    def _update_artifacts(self):
        if self._monitor is None:
            return
        self._monitor.open_output.configure(state="normal" if self._run_dir is not None else "disabled")
        self._monitor.open_metrics.configure(state="normal" if self._metrics_path is not None else "disabled")
        self._monitor.use_best.configure(state="normal" if self._best_path is not None else "disabled")
        self._monitor.evaluate_best.configure(state="normal" if self._best_path is not None else "disabled")
        self._monitor.export_model.configure(state="normal" if self._best_path is not None else "disabled")

    def _show_history(self):
        if self.host.busy:
            return
        output = self._path_values["output"].get().strip()
        if not output or not Path(output).is_dir():
            output = filedialog.askdirectory(parent=self, title="选择训练输出的上级目录")
        if not output:
            return
        try:
            runs = list_training_runs(Path(output))
        except (OSError, ValueError) as error:
            self.host.report_error(str(error))
            return
        window = dialog(self, "训练历史", "880x475")
        page = Page(window, "训练历史")
        page.pack(fill="both", expand=True)
        label(page.body, output, kind="caption", anchor="w").pack(fill="x", pady=(0, 7))
        table = Table(page.body, ("运行目录", "轮次", "设备", "最佳权重", "检查点"), (210, 85, 85, 115, 115),
                      empty="此目录下暂无 BoxLens 训练记录")
        table.pack(fill="both", expand=True)
        table.set_rows((run.directory.name, f"{run.completed} / {run.epochs or '—'}", run.device,
                        run.best.name if run.best else "—", run.last.name if run.last else "—") for run in runs)

        def select():
            keys = table.selected_keys()
            return runs[keys[0]] if keys else None

        def resume():
            run = select()
            if run is None:
                return
            try:
                options = resume_options(run)
            except ValueError as error:
                self.host.report_error(str(error))
                return
            window.destroy()
            self._start_training(options)

        def use(action):
            run = select()
            if run is not None:
                action(run)

        for name, action in (
            ("打开目录", lambda run: self._open(run.directory)),
            ("指标 CSV", lambda run: self._open(run.metrics)),
            ("导出 ONNX…", lambda run: self._export_model(run.best or run.last, parent=window)),
        ):
            button(page.header, name, lambda callback=action: use(callback), width=86).pack(side="right", padx=(0, 5))
        button(page.header, "断点续训", resume, kind="primary", width=87).pack(side="right", padx=(0, 5))
        if runs:
            table.select(0)

    def _export_model(self, weights, *, parent=None):
        if weights is None or self.host.busy or not self.host.confirm_checkpoint(weights):
            return
        try:
            image_size = self._number("imgsz")
        except (ValueError, RuntimeError) as error:
            self.host.report_error(str(error))
            return
        destination = filedialog.asksaveasfilename(parent=parent or self, title=f"导出固定输入 {image_size} × {image_size} ONNX",
                                                   initialfile=weights.with_suffix(".onnx").name,
                                                   initialdir=str(weights.parent), defaultextension=".onnx",
                                                   filetypes=[("ONNX 模型", "*.onnx")])
        if destination:
            self.host.start_job("导出 ONNX", lambda progress, stop:
                                export_onnx(weights, Path(destination), image_size=image_size, progress=progress,
                                            cancelled=stop),
                                lambda path: self.host.notice(f"已导出 ONNX · {path}"), notify=True)

    def _open(self, path):
        if path is None:
            return
        try:
            open_local_path(path)
        except OSError as error:
            self.host.report_error(f"无法打开 {path}\n{error}")

    def _use_best(self):
        if self._best_path is not None:
            self.host.use_model(self._best_path, "ai")

    def _evaluate_best(self):
        if self._best_path is not None:
            self.host.use_model(self._best_path, "evaluation", data_yaml=self._run_data)

    def destroy(self):
        if self._poll_id is not None:
            self.after_cancel(self._poll_id)
            self._poll_id = None
        super().destroy()
