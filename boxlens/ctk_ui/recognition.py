"""Standalone model recognition and live preview."""

from collections import deque
from dataclasses import dataclass
from pathlib import Path
from queue import Empty, Full, Queue
import tkinter as tk
from tkinter import filedialog, simpledialog
from time import monotonic

import customtkinter as ctk
from PIL import Image, ImageTk

from ..data import Cancelled
from ..recognition import IMAGE_EXTENSIONS, RecognitionModel, RecognitionOptions, validate_stream_url
from ..video import VIDEO_EXTENSIONS
from .common import COLORS, NumberEntry, Page, button, card, color, combo, dialog, font, frame, label
from .recognition_results import RecognitionResults


MODES = {"自动": "auto", "检测": "detect", "分割": "segment"}
SOURCES = {"images": "批量图片", "video": "本地视频", "camera": "摄像头", "desktop": "桌面", "stream": "视频流"}
LOAD_TITLE = "加载识别模型"


@dataclass(frozen=True)
class RecognitionRun:
    count: int
    failed: int
    images: bool
    cancelled: bool

    @property
    def status(self):
        if self.cancelled:
            return "已取消"
        if self.failed:
            return "部分完成" if self.count > self.failed else "失败"
        return "已完成"

    @property
    def summary(self):
        unit = "张图片" if self.images else "帧"
        detail = f"已处理 {self.count:,} {unit}"
        if self.failed:
            detail += f" · 失败 {self.failed:,} 张"
        return f"已停止 · {detail}" if self.cancelled else detail


@dataclass(frozen=True)
class Metrics:
    count: int = 0
    targets: int = 0
    last_targets: int = 0
    recent: float = 0
    total: float = 0
    fastest: float = float("inf")
    slowest: float = 0
    fps: float = 0
    device: str = ""

    def record(self, result, started):
        elapsed, found = result.elapsed_ms, len(result.detections)
        count = self.count + 1
        return Metrics(count, self.targets + found, found, elapsed, self.total + elapsed,
                       min(self.fastest, elapsed), max(self.slowest, elapsed),
                       count / max(.001, monotonic() - started), getattr(result, "device", "") or self.device)


class RecognitionPage(Page):
    def __init__(self, parent, host):
        super().__init__(parent, "模型识别", "用本地 YOLO 模型试跑检测或分割。")
        self.host = host
        self.model = None
        self._media_folder = str(Path.home())
        self._job = None
        self._poll_id = None
        self._errors = deque(maxlen=100)
        self._results = Queue(maxsize=48)
        self._latest_raw = deque(maxlen=1)
        self._latest_frame = deque(maxlen=1)
        self._latest_metrics = deque(maxlen=1)
        self._raw_frame = self._raw_photo = None
        self._displayed_frame = self._photo = None
        self._batch_total = self._batch_count = 0

        self.choose_model = button(self.header, "选择模型…", self._choose_model, kind="primary", width=95)
        self.choose_model.pack(side="right")
        self.stop_button = button(self.header, "停止", self._stop, width=59)
        self.stop_button.pack(side="right", padx=(0, 7))
        self.log_button = button(self.header, "识别日志", self._show_log, kind="flat", width=75)
        self.log_button.pack(side="right", padx=(0, 5))

        self.body.grid_columnconfigure(0, weight=1)
        self.body.grid_rowconfigure(1, weight=1)
        source_bar = frame(self.body)
        source_bar.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 10))
        self.source_buttons = []
        for kind, command in (("images", self._choose_images), ("video", self._choose_video),
                              ("camera", lambda: self._start("camera", 0)),
                              ("desktop", lambda: self._start("desktop", 1)), ("stream", self._choose_stream)):
            control = button(source_bar, SOURCES[kind] + ("…" if kind in {"images", "video", "stream"} else ""),
                             command, width=84)
            control.pack(side="left", padx=(0, 7))
            self.source_buttons.append(control)

        display = card(self.body)
        display.grid(row=1, column=0, sticky="nsew", padx=(0, 12))
        display.grid_columnconfigure(0, weight=1)
        display.grid_rowconfigure(0, weight=1)
        self.gallery = RecognitionResults(display)
        self.gallery.grid(row=0, column=0, sticky="nsew", padx=9, pady=(9, 0))
        self.live_view = frame(display)
        self.live_view.grid_columnconfigure((0, 1), weight=1, uniform="preview")
        self.live_view.grid_rowconfigure(1, weight=1)
        self.raw, self.raw_hint = self._preview_pane(0, "原画预览", "正在等待画面…")
        self.live, self.live_hint = self._preview_pane(1, "识别结果", "正在等待识别结果…")
        self.task_status = label(display, "选择 .pt 模型后即可开始识别。", kind="caption", anchor="w", width=1)
        self.task_status.grid(row=1, column=0, sticky="ew", padx=12, pady=(5, 6))
        self._build_inspector()
        self._set_controls()

    def _preview_pane(self, column, title, waiting):
        padx = (0, 4) if column == 0 else (4, 0)
        label(self.live_view, title, kind="field").grid(row=0, column=column, sticky="w", padx=padx, pady=(0, 5))
        canvas = tk.Canvas(self.live_view, width=1, height=1, highlightthickness=0, background=color("canvas"))
        canvas.grid(row=1, column=column, sticky="nsew", padx=padx)
        canvas.create_image(0, 0, tags="frame")
        canvas.bind("<Configure>", self._draw_live)
        canvas.bind("<Map>", self._draw_live)
        return canvas, label(canvas, waiting, kind="caption", fg_color=COLORS["canvas"])

    def _build_inspector(self):
        side = ctk.CTkScrollableFrame(
            self.body, width=220, fg_color=COLORS["panel"], border_width=1, border_color=COLORS["line"],
            corner_radius=9, scrollbar_button_color=COLORS["line"], scrollbar_button_hover_color=COLORS["muted"],
        )
        side.grid(row=1, column=1, sticky="nsew")
        side.grid_columnconfigure((0, 1), weight=1, uniform="parameters")
        label(side, "模型", kind="section").grid(row=0, column=0, sticky="w", padx=8, pady=(5, 0))
        self.model_details = button(side, "类别详情", self._show_model, kind="flat", height=27, width=70)
        self.model_details.grid(row=0, column=1, sticky="e", padx=4, pady=(5, 0))
        self.model_caption = label(side, "尚未加载", kind="caption", width=1, justify="left", anchor="w", wraplength=199)
        self.model_caption.grid(row=1, column=0, columnspan=2, sticky="ew", padx=8, pady=(0, 7))
        label(side, "推理参数", kind="section").grid(row=2, column=0, columnspan=2, sticky="w", padx=8, pady=(0, 5))
        defaults = RecognitionOptions()
        self.mode = combo(side, MODES, width=1, height=30)
        self.device = combo(side, ("auto", "cpu", "cuda:0"), width=1, height=30)
        self.confidence = NumberEntry(side, defaults.confidence, minimum=0, maximum=1, step=.05, decimals=2, width=1, height=30)
        self.iou = NumberEntry(side, defaults.iou, minimum=0, maximum=1, step=.05, decimals=2, width=1, height=30)
        self.image_size = NumberEntry(side, defaults.image_size, minimum=1, width=1, height=30)
        self.max_detections = NumberEntry(side, defaults.max_detections, minimum=1, width=1, height=30)
        self.workers = NumberEntry(side, defaults.workers, minimum=1, maximum=8, width=1, height=30)
        self._numbers = (("置信度", self.confidence), ("IoU", self.iou), ("输入尺寸", self.image_size),
                         ("最多目标数", self.max_detections), ("图片线程数", self.workers))
        for index, (caption, widget) in enumerate((("识别模式", self.mode), ("设备", self.device), *self._numbers)):
            row, column = divmod(index, 2)
            label(side, caption, kind="field").grid(row=3 + 2 * row, column=column, sticky="w", padx=8)
            widget.grid(row=4 + 2 * row, column=column, sticky="ew", padx=8, pady=(0, 4))
        label(side, "运行统计", kind="section").grid(row=11, column=0, columnspan=2, sticky="w", padx=8, pady=(7, 3))
        self.metrics_caption = label(side, "识别开始后显示统计。", kind="caption", width=1, anchor="w", justify="left")
        self.metrics_caption.grid(row=12, column=0, columnspan=2, sticky="ew", padx=8, pady=(0, 8))

    def _set_controls(self):
        active = self._job is not None
        self.choose_model.configure(state="disabled" if active else "normal")
        self.stop_button.configure(state="normal" if active and not self._job[-1].is_set() else "disabled")
        self.model_details.configure(state="normal" if self.model is not None else "disabled")
        for control in self.source_buttons:
            control.configure(state="normal" if self.model is not None and not active else "disabled")
        for control in (self.mode, self.device):
            control.configure(state="disabled" if active else "readonly")
        for _, control in self._numbers:
            control.configure(state="disabled" if active else "normal")

    def _ready(self):
        if self._job is not None or self.host.busy:
            self.host.notice("另一个任务正在运行。")
            return False
        return True

    def _choose_model(self):
        if self._ready():
            path = filedialog.askopenfilename(parent=self, title="选择 YOLO 模型", filetypes=[("PyTorch 模型", "*.pt")],
                                              initialdir=self.model.path.parent if self.model else self._media_folder)
            if path:
                self.set_model(Path(path))

    def set_model(self, path):
        if not self._ready():
            return
        path = Path(path)
        if path.suffix.lower() != ".pt":
            self.host.report_error("模型识别需要本地 Ultralytics YOLO .pt 权重。")
            return
        if not self.host.confirm_checkpoint(path):
            return

        def work(progress, stopped):
            if stopped():
                raise Cancelled("模型加载已取消。")
            progress(0, 0, path.name)
            model = RecognitionModel(path)
            if stopped():
                raise Cancelled("模型加载已取消。")
            return model

        if self._start_job(LOAD_TITLE, work, self._loaded):
            self.task_status.configure(text=f"正在加载 {path.name}…")

    def _loaded(self, model):
        self.model = model
        self.gallery.reset(model.names)
        self._show_gallery()
        self._errors.clear()
        self.metrics_caption.configure(text="识别开始后显示统计。")
        self.model_caption.configure(text=f"{model.path.name}\n{model.task} · {len(model.names)} 个类别")
        self.task_status.configure(text="模型已加载。选择图片或实时来源开始识别。")

    def _choose_images(self):
        if self._ready():
            selected = filedialog.askopenfilenames(
                parent=self, title="选择待识别图片", initialdir=self._media_folder,
                filetypes=[("图片", " ".join(f"*{suffix}" for suffix in IMAGE_EXTENSIONS)), ("所有文件", "*.*")],
            )
            if selected:
                paths = tuple(Path(path) for path in selected)
                self._media_folder = str(paths[0].parent)
                self._start("images", paths)

    def _choose_video(self):
        if self._ready():
            selected = filedialog.askopenfilename(
                parent=self, title="选择待识别视频", initialdir=self._media_folder,
                filetypes=[("视频", " ".join(f"*{suffix}" for suffix in VIDEO_EXTENSIONS)), ("所有文件", "*.*")],
            )
            if selected:
                source = Path(selected)
                self._media_folder = str(source.parent)
                self._start("video", source)

    def _choose_stream(self):
        if not self._ready():
            return
        url = simpledialog.askstring("打开视频流", "输入 RTSP、HTTP 或 HTTPS 视频流地址", parent=self)
        if url is not None:
            try:
                source = validate_stream_url(url)
            except ValueError as error:
                self.host.report_error(str(error))
            else:
                self._start("stream", source)

    def _read_settings(self):
        values = []
        for caption, control in self._numbers:
            try:
                values.append(control.value())
            except ValueError as error:
                raise ValueError(f"{caption}：{error}") from error
        confidence, iou, image_size, max_detections, workers = values
        return RecognitionOptions(MODES[self.mode.get()], confidence, iou, image_size,
                                  max_detections, self.device.get(), workers)

    def _start(self, kind, source):
        if self.model is None or not self._ready():
            return
        try:
            options = self._read_settings()
        except ValueError as error:
            self.host.report_error(str(error))
            return
        model = self.model
        images = kind == "images"

        def work(progress, stopped):
            metrics = Metrics()
            count = failed = 0
            started = monotonic()
            if images:
                progress(0, len(source), "正在读取图片…")
                for result in model.batch_images(source, options, stopped):
                    while True:
                        try:
                            self._results.put(result, timeout=.08)
                            break
                        except Full:
                            if stopped():
                                return RecognitionRun(count, failed, True, True)
                    count += 1
                    if result.error:
                        failed += 1
                    else:
                        metrics = metrics.record(result, started)
                        self._latest_metrics.append(metrics)
                    progress(count, len(source), result.path.name)
            else:
                progress(0, 0, "正在打开来源…")
                for result in model.live_frames(kind, source, options, stopped, preview=self._latest_raw.append):
                    count += 1
                    metrics = metrics.record(result, started)
                    self._latest_frame.append(result.image)
                    self._latest_metrics.append(metrics)
                    progress(result.index or count, result.total, f"已识别 {count:,} 帧")
            return RecognitionRun(count, failed, images, stopped())

        def done(run):
            self.task_status.configure(text=run.summary)
            if run.count == run.failed:
                self.metrics_caption.configure(text="本次没有可统计的推理结果。")
            if not images:
                self._finish_preview("识别已停止" if run.cancelled else "没有可显示的结果")

        if self._start_job(f"识别 · {SOURCES[kind]}", work, done):
            self._batch_total = len(source) if images else 0
            self._batch_count = 0
            self._errors.clear()
            self.metrics_caption.configure(text="正在等待识别结果…")
            if images:
                self.gallery.reset(model.names)
                self._show_gallery()
                self.task_status.configure(text=f"正在识别 0 / {len(source):,} 张图片")
            else:
                self.gallery.grid_remove()
                self._clear_preview()
                self.live_view.grid(row=0, column=0, sticky="nsew", padx=9, pady=(9, 0))
                self.raw_hint.configure(text="正在等待画面…")
                self.raw_hint.place(relx=.5, rely=.5, anchor="center")
                self.live_hint.configure(text="正在等待识别结果…")
                self.live_hint.place(relx=.5, rely=.5, anchor="center")
                self.task_status.configure(text=f"正在识别 · {SOURCES[kind]}")

    def _start_job(self, title, work, done):
        def complete(result):
            self._finish_job()
            done(result)
            self._set_controls()

        if not self.host.start_job(title, work, complete, blocking=False):
            return False
        self._job = self.host.jobs.current
        self._set_controls()
        self._poll_id = self.after(30, self._poll)
        return True

    def _stop(self):
        if self._job is not None and self._job is self.host.jobs.current:
            self.host.cancel_job()
            self.task_status.configure(text="正在停止，等待当前步骤结束…")
            self._set_controls()

    def _poll(self):
        self._poll_id = None
        if self.host.jobs.current is not self._job:
            title = self._job[0]
            self._finish_job()
            match = next((entry for entry in self.host.jobs.entries if entry[0] == title), None)
            if match:
                _, status, detail, _ = match
                self.task_status.configure(text=f"{status} · {detail.splitlines()[0]}")
                if status == "失败":
                    self._errors.append(detail)
                if self.live_view.winfo_manager():
                    self._finish_preview(status)
            return
        self._drain()
        if self._job[-1].is_set() and self.stop_button.cget("state") != "disabled":
            self._set_controls()
        self._poll_id = self.after(30 if self.live_view.winfo_manager() else 50, self._poll)

    def _drain(self):
        batch = []
        for _ in range(self._results.maxsize):
            try:
                item = self._results.get_nowait()
            except Empty:
                break
            batch.append(item)
            if item.error:
                self._errors.append(f"{item.path}\n{item.error}")
        if batch:
            self._batch_count += len(batch)
            self.gallery.add_results(batch)
            if not self._job[-1].is_set():
                self.task_status.configure(text=f"正在识别 {self._batch_count:,} / {self._batch_total:,} 张图片")
        if self._latest_raw:
            self._raw_frame = self._latest_raw.pop()
            self.raw_hint.place_forget()
            self._raw_photo = self._paint_preview(self.raw, self._raw_frame)
        if self._latest_frame:
            self._displayed_frame = self._latest_frame.pop()
            self.live_hint.place_forget()
            self._photo = self._paint_preview(self.live, self._displayed_frame)
        if self._latest_metrics:
            stats = self._latest_metrics.pop()
            self.metrics_caption.configure(text=(
                f"设备  {stats.device or self.device.get()}\n"
                f"推理吞吐  {stats.fps:.1f} FPS\n"
                f"最近 / 平均  {stats.recent:.1f} / {stats.total / stats.count:.1f} ms\n"
                f"最快 / 最慢  {stats.fastest:.1f} / {stats.slowest:.1f} ms\n"
                f"目标  当前 {stats.last_targets:,} · 平均 {stats.targets / stats.count:.1f}\n"
                f"累计目标  {stats.targets:,}"
            ))

    def _finish_job(self):
        if self._poll_id is not None:
            self.after_cancel(self._poll_id)
            self._poll_id = None
        self._drain()
        if self._batch_total:
            self.gallery.finish()
        self._batch_total = 0
        self._job = None
        self._set_controls()

    def _show_gallery(self):
        self.live_view.grid_remove()
        self._clear_preview()
        self.gallery.grid()

    def _clear_preview(self):
        self.raw_hint.place_forget()
        self.live_hint.place_forget()
        self._raw_frame = self._raw_photo = None
        self._displayed_frame = self._photo = None
        for canvas in (self.raw, self.live):
            canvas.itemconfigure("frame", image="")

    def _finish_preview(self, message):
        if self._raw_frame is None:
            self.raw_hint.configure(text=message)
        if self._displayed_frame is None:
            self.live_hint.configure(text=message)

    def _draw_live(self, event):
        if event.widget is self.raw:
            self._raw_photo = self._paint_preview(self.raw, self._raw_frame)
        else:
            self._photo = self._paint_preview(self.live, self._displayed_frame)

    @staticmethod
    def _paint_preview(canvas, source):
        width, height = canvas.winfo_width(), canvas.winfo_height()
        if source is None or not canvas.winfo_ismapped() or min(width, height) < 2:
            return
        with source.copy() as image:
            image.thumbnail((width, height), Image.Resampling.BILINEAR)
            photo = ImageTk.PhotoImage(image, master=canvas)
        canvas.itemconfigure("frame", image=photo)
        canvas.coords("frame", width // 2, height // 2)
        return photo

    def apply_preferences(self):
        for canvas in (self.raw, self.live):
            canvas.configure(background=color("canvas"))
        self.gallery.apply_preferences()

    def destroy(self):
        if self._poll_id is not None:
            self.after_cancel(self._poll_id)
        if self._job is not None:
            self._job[-1].set()
        super().destroy()

    def _show_model(self):
        if self.model is not None:
            classes = "\n".join(f"{index}  {name}" for index, name in self.model.names.items())
            self._show_text("识别模型", f"{self.model.path}\n\n任务  {self.model.task}\n类别  {len(self.model.names)}\n\n{classes}")

    def _show_log(self):
        self._show_text("识别日志", "\n\n".join(self._errors) or "暂无错误记录。")

    def _show_text(self, title, content):
        window = dialog(self, title, "560x390")
        text = ctk.CTkTextbox(window, fg_color=COLORS["panel"], text_color=COLORS["text"], font=font(), wrap="word")
        text.pack(fill="both", expand=True, padx=12, pady=12)
        text.insert("1.0", content)
        text.configure(state="disabled")
