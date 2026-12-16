"""BoxLens workspace for turning video files into images for annotation."""

from pathlib import Path
from queue import Empty, SimpleQueue
import tkinter as tk
from tkinter import filedialog, messagebox

from ..video import VIDEO_EXTENSIONS, FrameOptions, VideoResult, export_frames, scan_videos
from .common import Page, Table, button, card, combo, entry, frame, label, open_local_path


MODES = {"按秒": "seconds", "按帧": "frames"}
LAYOUTS = {"每个视频一个文件夹": "per_video", "全部放在同一文件夹": "flat"}
STATES = {"ready": "待处理", "running": "正在截帧", "done": "已完成", "failed": "失败",
          "cancelled": "已取消", "pending": "未处理"}


class VideoPage(Page):
    def __init__(self, parent, host):
        super().__init__(parent, "视频截帧", "从视频中批量提取图片，用于创建或扩充标注数据集。")
        self.host = host
        self.videos = {}
        self.rows = {}
        self.updates = SimpleQueue()
        self._running = None
        self._poll_id = None
        self.start = button(self.header, "开始截帧", self._export, kind="primary", width=103)
        self.start.pack(side="right")
        self.cancel = button(self.header, "取消", host.cancel_job, width=60)
        self.cancel.pack(side="right", padx=(0, 8))

        self.body.grid_columnconfigure(0, weight=1)
        self.body.grid_columnconfigure(1, minsize=270)
        self.body.grid_rowconfigure(0, weight=1)
        self._build_queue()
        self._build_options()
        self._set_controls()

    def _build_queue(self):
        queue = card(self.body)
        queue.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        toolbar = frame(queue)
        toolbar.pack(fill="x", padx=14, pady=(13, 8))
        label(toolbar, "视频队列", kind="section").pack(side="left")
        self.add_folder = button(toolbar, "添加文件夹…", self._choose_folder, width=103)
        self.add_folder.pack(side="right")
        self.add_files = button(toolbar, "添加视频…", self._choose_files, width=91)
        self.add_files.pack(side="right", padx=(0, 7))
        self.table = Table(queue, ("视频文件", "状态", "图片数"), (226, 86, 68), multiple=True, height=5,
                           empty="添加视频，或从文件夹及其子文件夹导入。")
        self.table.pack(fill="both", expand=True, padx=14)
        self.table.tree.bind("<<TreeviewSelect>>", lambda _event: self._set_controls())
        self.table.tree.bind("<Double-1>", self._show_result)
        actions = frame(queue)
        actions.pack(fill="x", padx=14, pady=(8, 6))
        self.count = label(actions, "0 个视频", kind="caption")
        self.count.pack(side="left")
        self.clear = button(actions, "清空", self._clear, kind="flat", width=53, height=29)
        self.clear.pack(side="right")
        self.remove = button(actions, "移除所选", self._remove, kind="flat", width=78, height=29)
        self.remove.pack(side="right", padx=(0, 4))
        self.details = button(actions, "查看详情", self._show_result, kind="flat", width=77, height=29)
        self.details.pack(side="right", padx=(0, 4))
        self.selection_hint = label(queue, "双击视频可查看源路径和截帧结果。", kind="caption", width=1, anchor="w")
        self.selection_hint.pack(fill="x", padx=14, pady=(0, 12))

    def _build_options(self):
        options = card(self.body)
        options.grid(row=0, column=1, sticky="nsew")
        form = frame(options)
        form.pack(fill="x", padx=15, pady=13)
        form.grid_columnconfigure(0, weight=1, uniform="settings")
        form.grid_columnconfigure(1, weight=1, uniform="settings")
        label(form, "截帧设置", kind="section").grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 8))

        label(form, "采样方式", kind="field").grid(row=1, column=0, sticky="w")
        self.interval_label = label(form, "时间间隔（秒）", kind="field")
        self.interval_label.grid(row=1, column=1, sticky="w", padx=(8, 0))
        self.mode = combo(form, MODES, command=self._mode_changed, width=1)
        self.mode.grid(row=2, column=0, sticky="ew")
        self.intervals = {"按秒": "1", "按帧": "30"}
        self.last_mode = "按秒"
        self.interval = tk.StringVar(self, value=self.intervals[self.last_mode])
        self.interval_entry = entry(form, textvariable=self.interval, width=1)
        self.interval_entry.grid(row=2, column=1, sticky="ew", padx=(8, 0))
        self.sampling_hint = label(form, "从首帧开始，按时间戳取帧。", kind="caption", anchor="w")
        self.sampling_hint.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(3, 8))

        label(form, "图片格式", kind="field").grid(row=4, column=0, sticky="w")
        label(form, "长边上限（像素）", kind="field").grid(row=4, column=1, sticky="w", padx=(8, 0))
        self.image_format = combo(form, ("JPG", "PNG"), width=1)
        self.image_format.grid(row=5, column=0, sticky="ew")
        self.max_edge = entry(form, placeholder_text="原始尺寸", width=1)
        self.max_edge.grid(row=5, column=1, sticky="ew", padx=(8, 0))

        label(form, "并发视频数", kind="field").grid(row=6, column=0, sticky="w", pady=(11, 0))
        self.workers = combo(form, ("1", "2", "3", "4"), width=80)
        self.workers.set("2")
        self.workers.grid(row=6, column=1, sticky="e", pady=(11, 0))
        label(form, "保存方式", kind="field").grid(row=7, column=0, columnspan=2, sticky="w", pady=(10, 0))
        self.layout = combo(form, LAYOUTS, width=1)
        self.layout.grid(row=8, column=0, columnspan=2, sticky="ew")
        saved_layout = self.host.settings.get("video_layout")
        if isinstance(saved_layout, str) and saved_layout in LAYOUTS:
            self.layout.set(saved_layout)

        label(form, "输出目录", kind="field").grid(row=9, column=0, columnspan=2, sticky="w", pady=(10, 0))
        output_row = frame(form)
        output_row.grid(row=10, column=0, columnspan=2, sticky="ew")
        saved_path = self.host.settings.get("video_output")
        self.output = tk.StringVar(self, value=saved_path if isinstance(saved_path, str) else "")
        entry(output_row, textvariable=self.output, state="readonly", width=1).pack(side="left", fill="x", expand=True)
        self.choose_output = button(output_row, "选择…", self._choose_output, width=61)
        self.choose_output.pack(side="right", padx=(7, 0))
        self.open_output = button(form, "打开输出文件夹", self._open_output, kind="flat", height=29)
        self.open_output.grid(row=11, column=0, columnspan=2, sticky="w", pady=(5, 0))

    def _mode_changed(self, choice):
        self.intervals[self.last_mode] = self.interval.get()
        self.last_mode = choice
        self.interval.set(self.intervals[choice])
        self.interval_label.configure(text="帧间隔" if choice == "按帧" else "时间间隔（秒）")
        self.sampling_hint.configure(text="从首帧开始，例如取第 1、31、61 帧。" if choice == "按帧"
                                     else "从首帧开始，按时间戳取帧。")

    def _set_controls(self):
        normal = self._running is None
        selected = self.table.selected_keys()
        first = self.videos.get(selected[0]) if selected else None
        for control, enabled in ((self.start, normal and self.videos), (self.cancel, not normal),
                                 (self.add_files, normal), (self.add_folder, normal), (self.choose_output, normal),
                                 (self.clear, normal and self.videos), (self.remove, normal and selected),
                                 (self.open_output, (first and first.output) or self.output.get()),
                                 (self.details, first)):
            control.configure(state="normal" if enabled else "disabled")
        for control in (self.mode, self.image_format, self.layout, self.workers):
            control.configure(state="readonly" if normal else "disabled")
        for control in (self.interval_entry, self.max_edge):
            control.configure(state="normal" if normal else "disabled")
        self.count.configure(text=f"{len(self.videos):,} 个视频")
        hint = "双击视频可查看源路径和截帧结果。"
        if first:
            hint = first.error.splitlines()[0] if first.error else str(first.source)
        self.selection_hint.configure(text=hint)

    @staticmethod
    def _values(video):
        return video.source.name, STATES[video.status], f"{video.frames:,}" if video.status not in {"ready", "pending"} else "—"

    def _rebuild_queue(self):
        self.table.set_rows((self._values(video) for video in self.videos.values()), self.videos)
        self.rows = {path: iid for iid, path in self.table.keys.items()}
        self._set_controls()

    def _apply_result(self, result):
        self.videos[result.source] = result
        self.table.tree.item(self.rows[result.source], values=self._values(result))

    def _remove(self):
        for path in self.table.selected_keys():
            del self.videos[path]
        self._rebuild_queue()

    def _clear(self):
        self.videos.clear()
        self._rebuild_queue()

    def _choose_files(self):
        if self.host.busy:
            self.host.notice("另一个任务正在运行。")
            return
        paths = filedialog.askopenfilenames(parent=self, title="选择视频",
                                            filetypes=[("视频文件", " ".join(f"*{suffix}" for suffix in VIDEO_EXTENSIONS)),
                                                       ("所有文件", "*.*")])
        self._import([Path(path) for path in paths])

    def _choose_folder(self):
        if self.host.busy:
            self.host.notice("另一个任务正在运行。")
            return
        path = filedialog.askdirectory(parent=self, title="选择包含视频的文件夹")
        if path:
            self._import([Path(path)])

    def _import(self, paths):
        if not paths:
            return
        existing = tuple(self.videos)

        def work(progress, stopped):
            progress(0, 0, "正在查找视频文件…")
            return scan_videos(paths, existing=existing, stopped=stopped)

        def imported(result):
            for path in result.paths:
                self.videos[path] = VideoResult(path, "ready")
            self._rebuild_queue()
            message = f"已添加 {len(result.paths):,} 个视频" if result.paths else "没有找到可添加的新视频。"
            if result.inaccessible:
                message += f" · {result.inaccessible:,} 处无法读取"
            self.host.notice(message)

        self._start_job("导入视频", work, imported)

    def _choose_output(self):
        current = self.output.get()
        path = filedialog.askdirectory(parent=self, title="选择截帧输出目录",
                                       initialdir=current or self.host.last_location)
        if path:
            self.output.set(path)
            self._set_controls()
        return path

    def _open_output(self):
        selected = self.table.selected_keys()
        result = self.videos[selected[0]] if selected else None
        path = result.output if result and result.output else self.output.get()
        if not path:
            return
        try:
            open_local_path(str(path))
        except OSError as error:
            self.host.report_error(f"无法打开输出目录：{error}")

    def _show_result(self, event=None):
        if event is not None and not self.table.tree.identify_row(event.y):
            return
        keys = self.table.selected_keys()
        if not keys:
            return
        video = self.videos[keys[0]]
        details = [str(video.source), f"状态：{STATES[video.status]} · 已导出 {video.frames:,} 张"]
        if video.output:
            details.append(f"输出：{video.output}")
        if video.error:
            details.append(video.error)
        messagebox.showinfo("视频详情", "\n\n".join(details), parent=self)

    def _export(self):
        if self.host.busy:
            self.host.notice("另一个任务正在运行。")
            return
        try:
            edge = self.max_edge.get().strip()
            if edge and (not edge.isascii() or not edge.isdecimal() or len(edge) > 5):
                raise ValueError("长边上限请输入 1 到 16384 之间的整数，或留空。")
            options = FrameOptions(MODES[self.mode.get()], self.interval.get(), self.image_format.get().lower(),
                                   LAYOUTS[self.layout.get()], int(edge) if edge else None, int(self.workers.get()))
        except ValueError as error:
            self.host.report_error(str(error))
            return
        destination = self.output.get() or self._choose_output()
        if not destination or not self.videos:
            return
        root = Path(destination)
        paths = tuple(self.videos)

        def work(progress, stopped):
            return export_frames(paths, root, options, progress=progress, stopped=stopped, update=self.updates.put)

        def exported(result):
            for video in result.videos:
                self._apply_result(video)
            self._set_controls()

        settings = {"video_output": destination, "video_layout": self.layout.get()}
        if any(self.host.settings.get(key) != value for key, value in settings.items()):
            self.host.settings.update(settings)
            try:
                self.host.save_settings()
            except OSError:
                pass
        if self._start_job("视频截帧", work, exported, notify=True):
            for path in paths:
                self._apply_result(VideoResult(path, "pending"))
            self._set_controls()

    def _start_job(self, name, work, done, *, notify=False):
        def complete(result):
            self._finish_job()
            done(result)

        if not self.host.start_job(name, work, complete, notify=notify, blocking=False):
            return False
        self._running = self.host.jobs.current
        self._set_controls()
        self._poll_id = self.after(90, self._poll_results)
        return True

    def _poll_results(self):
        self._poll_id = None
        if self.host.jobs.current is not self._running:
            self._finish_job()
            return
        for _ in range(350):
            try:
                result = self.updates.get_nowait()
            except Empty:
                break
            self._apply_result(result)
        self._set_controls()
        self._poll_id = self.after(90, self._poll_results)

    def _finish_job(self):
        if self._poll_id is not None:
            self.after_cancel(self._poll_id)
            self._poll_id = None
        self._running = None
        self.updates = SimpleQueue()
        self._set_controls()
