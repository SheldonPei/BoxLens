"""Queue videos and export source frames from the main workspace."""

from pathlib import Path
from queue import Empty, SimpleQueue

from PyQt6.QtCore import Qt, QTimer, QUrl
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import (
    QApplication, QAbstractItemView, QComboBox, QFileDialog, QGridLayout, QLineEdit, QScrollArea,
    QSizePolicy, QSpinBox,
)

from ..video import VIDEO_EXTENSIONS, FrameOptions, VideoResult, export_frames, scan_videos
from .common import Page, button, card, column, row, table, text_label
from .media_drop import LocalFileDrop
from .motion import SmoothProgress
from .video_preview import VideoPreview


MODES = {"按秒": "seconds", "按帧": "frames"}
LAYOUTS = {"每个视频一个文件夹": "per_video", "全部放在同一文件夹": "flat"}
STATES = {"ready": "待处理", "running": "正在截帧", "done": "已完成", "failed": "失败",
          "cancelled": "已取消", "pending": "未处理"}


class VideoPage(Page):
    def __init__(self, host):
        super().__init__("视频截帧", "从视频批量提取图片，用于创建或扩充标注数据集。")
        self.host = host
        self.videos = {}
        self.paths = ()
        self.rows = {}
        self.updates = SimpleQueue()
        self._running = None
        self._previous_results = ()
        self._export_paths = ()
        self._selection_path = None
        self.timer = QTimer(self)
        self.timer.setInterval(90)
        self.timer.timeout.connect(self._poll_results)
        self.start = button("开始截帧", self._export, "primary")
        self.cancel = button("取消", self.host.cancel_job)
        self.header.addWidget(self.cancel)
        self.header.addWidget(self.start)
        workspace = row(spacing=12)
        workspace.addWidget(self._build_queue(), 1)
        options = QScrollArea()
        options.setWidgetResizable(True)
        options.setMinimumWidth(278)
        options.setMaximumWidth(332)
        options.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        options.setWidget(self._build_options())
        workspace.addWidget(options)
        self.body.addLayout(workspace, 1)
        self._set_controls()

    def _build_queue(self):
        panel = self.drop_zone = LocalFileDrop(self._can_drop, self._import)
        content = column(panel, margins=(12, 10, 12, 12))
        toolbar = row()
        toolbar.addWidget(text_label("视频队列", "section"), 1)
        self.add_files = button("添加视频…", self._choose_files)
        self.add_folder = button("添加文件夹…", self._choose_folder)
        toolbar.addWidget(self.add_files)
        toolbar.addWidget(self.add_folder)
        content.addLayout(toolbar)
        self.drop_hint = text_label("将视频文件或文件夹拖到队列", "muted")
        content.addWidget(self.drop_hint)
        self.view, self.model = table(("视频文件", "状态", "图片数"))
        self.view.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.view.setColumnWidth(1, 90)
        self.view.setColumnWidth(2, 65)
        self.view.selectionModel().selectionChanged.connect(self._set_controls)
        content.addWidget(self.view, 1)
        footer = row()
        self.count = text_label("0 个视频", "caption")
        self.remove = button("移除所选", self._remove)
        self.clear = button("清空", self._clear)
        self.retry = button("重试失败", self._retry_failed)
        footer.addWidget(self.count, 1)
        footer.addWidget(self.retry)
        footer.addWidget(self.remove)
        footer.addWidget(self.clear)
        content.addLayout(footer)
        self.queue_progress = SmoothProgress(motion_enabled=lambda: self.host.motion_enabled())
        self.queue_progress.setTextVisible(False)
        self.queue_progress.setAccessibleName("已处理视频")
        self.queue_progress.setMaximumHeight(6)
        self.queue_progress.hide()
        content.addWidget(self.queue_progress)
        detail = card()
        detail_layout = column(detail, margins=(9, 6, 9, 6), spacing=3)
        detail_header = row()
        self.selection_title = text_label("", "section")
        self.selection_title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        detail_header.addWidget(self.selection_title, 1)
        self.copy_source = button("复制路径", self._copy_source, "flat")
        detail_header.addWidget(self.copy_source)
        self.preview_button = button("预览视频", self._toggle_preview, "flat")
        detail_header.addWidget(self.preview_button)
        detail_layout.addLayout(detail_header)
        self.copy_timer = QTimer(self, interval=1000, singleShot=True)
        self.copy_timer.timeout.connect(lambda: self.copy_source.setText("复制路径"))
        self.selection_hint = text_label("", "caption", wrap=True)
        self.selection_hint.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        detail_layout.addWidget(self.selection_hint)
        self.preview = VideoPreview()
        detail_layout.addWidget(self.preview)
        self.selection_detail = detail
        content.addWidget(detail)
        return panel

    def _build_options(self):
        panel = card()
        content = column(panel, margins=(13, 12, 13, 12))
        content.addWidget(text_label("截帧设置", "section"))
        form = QGridLayout()
        self.mode = QComboBox()
        self.mode.addItems(tuple(MODES))
        self.intervals = {"按秒": "1", "按帧": "30"}
        self.last_mode = self.mode.currentText()
        self.interval = QLineEdit(self.intervals[self.last_mode])
        self.interval_label = text_label("时间间隔（秒）")
        self.interval_label.setBuddy(self.interval)
        self.image_format = QComboBox()
        self.image_format.addItems(("JPG", "PNG"))
        self.max_edge = QLineEdit()
        self.max_edge.setPlaceholderText("原始尺寸")
        label = text_label("采样方式")
        label.setBuddy(self.mode)
        form.addWidget(label, 0, 0)
        form.addWidget(self.interval_label, 0, 1)
        form.addWidget(self.mode, 1, 0)
        form.addWidget(self.interval, 1, 1)
        self.sampling_hint = text_label("从首帧开始，按时间戳取帧。", "caption", wrap=True)
        form.addWidget(self.sampling_hint, 2, 0, 1, 2)
        for index, (name, control) in enumerate((("图片格式", self.image_format), ("长边上限（像素）", self.max_edge))):
            label = text_label(name)
            label.setBuddy(control)
            form.addWidget(label, 3, index)
            form.addWidget(control, 4, index)
        self.workers = QSpinBox()
        self.workers.setRange(1, 4)
        self.workers.setValue(2)
        workers_title = text_label("并发视频数")
        workers_title.setBuddy(self.workers)
        form.addWidget(workers_title, 5, 0)
        form.addWidget(self.workers, 5, 1)
        content.addLayout(form)
        self.layout = QComboBox()
        self.layout.addItems(tuple(LAYOUTS))
        saved_layout = self.host.settings.get("video_layout")
        if isinstance(saved_layout, str) and saved_layout in LAYOUTS:
            self.layout.setCurrentText(saved_layout)
        layout_title = text_label("保存方式")
        layout_title.setBuddy(self.layout)
        content.addWidget(layout_title)
        content.addWidget(self.layout)
        saved_output = self.host.settings.get("video_output")
        self.output = QLineEdit(saved_output if isinstance(saved_output, str) else "")
        self.output.setReadOnly(True)
        self.output.setPlaceholderText("选择截帧输出目录")
        output_title = text_label("输出目录")
        output_title.setBuddy(self.output)
        content.addWidget(output_title)
        output = row()
        self.choose_output = button("选择…", self._choose_output)
        output.addWidget(self.output, 1)
        output.addWidget(self.choose_output)
        content.addLayout(output)
        self.open_output = button("打开输出文件夹", self._open_output)
        content.addWidget(self.open_output)
        content.addStretch()
        self.mode.currentTextChanged.connect(self._mode_changed)
        return panel

    def _mode_changed(self, choice):
        self.intervals[self.last_mode] = self.interval.text()
        self.last_mode = choice
        self.interval.setText(self.intervals[choice])
        frames = choice == "按帧"
        self.interval_label.setText("帧间隔" if frames else "时间间隔（秒）")
        self.sampling_hint.setText("从首帧开始，例如取第 1、31、61 帧。" if frames else "从首帧开始，按时间戳取帧。")

    def _selected(self):
        return tuple(self.paths[index.row()] for index in self.view.selectionModel().selectedRows())

    def _set_controls(self, *_):
        ready = self._running is None
        selected = self._selected()
        first = self.videos.get(selected[0]) if selected else None
        selected_path = first.source if first else None
        if selected_path != self._selection_path:
            self._selection_path = selected_path
            self.copy_timer.stop()
            self.copy_source.setText("复制路径")
            if not self.preview.isHidden():
                if ready and selected_path is not None:
                    self.preview.open(selected_path)
                else:
                    self._close_preview()
        for control, enabled in ((self.start, ready and self.videos),
                                 (self.cancel, not ready and not self._running.stop.is_set()),
                                 (self.add_files, ready), (self.add_folder, ready), (self.choose_output, ready),
                                 (self.clear, ready and self.videos), (self.remove, ready and selected),
                                 (self.retry, ready and any(video.status == "failed" for video in self.videos.values())),
                                 (self.open_output, (first and first.output) or self.output.text())):
            control.setEnabled(bool(enabled))
        for control in (self.mode, self.image_format, self.layout, self.workers, self.interval, self.max_edge):
            control.setEnabled(ready)
        export = self._export_paths
        self.queue_progress.setVisible(bool(export))
        if export:
            completed = sum(self.videos[path].status in {"done", "failed", "cancelled"} for path in export)
            self.queue_progress.setRange(0, len(export))
            self.queue_progress.setValue(completed)
            self.count.setText(f"已处理 {completed:,} / {len(export):,}")
            self.start.setText("正在截帧…")
        else:
            self.count.setText(f"{len(self.videos):,} 个视频")
            self.start.setText("开始截帧")
        self.drop_hint.setVisible(ready)
        self.selection_detail.setVisible(first is not None)
        self.preview_button.setEnabled(ready and first is not None)
        if not ready and not self.preview.isHidden():
            self._close_preview()
        if first:
            self.selection_title.setText(
                self.selection_title.fontMetrics().elidedText(first.source.name, Qt.TextElideMode.ElideMiddle, 270))
            self.selection_title.setToolTip(str(first.source))
            details = [f"{STATES[first.status]} · 已导出 {first.frames:,} 张"]
            if first.output:
                details.append(f"输出目录：{first.output}")
            if first.error:
                details.append(first.error.splitlines()[0])
            self.selection_hint.setText("\n".join(details))
            self.selection_hint.setToolTip(first.error or str(first.source))

    def _copy_source(self):
        selected = self._selected()
        if selected:
            QApplication.clipboard().setText(str(selected[0]))
            self.copy_source.setText("✓ 已复制")
            self.copy_timer.start()

    def _toggle_preview(self):
        if not self.preview.isHidden():
            self._close_preview()
        elif self._selection_path is not None and not self.host.busy:
            self.preview.open(self._selection_path)
            self.preview_button.setText("收起预览")

    def _close_preview(self):
        self.preview.stop()
        self.preview.hide()
        self.preview_button.setText("预览视频")

    def hideEvent(self, event):
        self._close_preview()
        super().hideEvent(event)

    @staticmethod
    def _values(video):
        count = f"{video.frames:,}" if video.status not in {"ready", "pending"} else "—"
        return video.source.name, STATES[video.status], count

    def _rebuild_queue(self):
        self.paths = tuple(self.videos)
        self.rows = {path: index for index, path in enumerate(self.paths)}
        self.model.set_rows(self._values(video) for video in self.videos.values())
        self._set_controls()

    def _apply_result(self, result):
        index = self.rows[result.source]
        self.videos[result.source] = result
        self.model.rows[index] = self._values(result)
        self.model.dataChanged.emit(self.model.index(index, 0), self.model.index(index, 2))

    def _remove(self):
        for path in self._selected():
            del self.videos[path]
        self._rebuild_queue()

    def _clear(self):
        self.videos.clear()
        self._rebuild_queue()

    def _choose_files(self):
        if self.host.busy:
            self.host.notice("另一个任务正在运行。")
            return
        extensions = " ".join(f"*{suffix}" for suffix in VIDEO_EXTENSIONS)
        files, _ = QFileDialog.getOpenFileNames(self, "选择视频", "", f"视频文件 ({extensions});;所有文件 (*)")
        self._import(tuple(Path(path) for path in files))

    def _choose_folder(self):
        if self.host.busy:
            self.host.notice("另一个任务正在运行。")
            return
        directory = QFileDialog.getExistingDirectory(self, "选择包含视频的文件夹")
        if directory:
            self._import((Path(directory),))

    def _can_drop(self, paths):
        return not self.host.busy and all(
            path.is_dir() or (path.is_file() and path.suffix.casefold() in VIDEO_EXTENSIONS) for path in paths
        )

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
        path = QFileDialog.getExistingDirectory(self, "选择截帧输出目录", self.output.text() or self.host.last_location)
        if path:
            self.output.setText(path)
            self._set_controls()
        return path

    def _open_output(self):
        selected = self._selected()
        first = self.videos[selected[0]] if selected else None
        path = (first.output if first else None) or self.output.text()
        if path and not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
            self.host.report_error(f"无法打开输出目录：{path}")

    def _export(self):
        self._start_export(tuple(self.videos))

    def _retry_failed(self):
        self._start_export(tuple(path for path, video in self.videos.items() if video.status == "failed"))

    def _start_export(self, paths):
        if self.host.busy:
            self.host.notice("另一个任务正在运行。")
            return
        try:
            edge = self.max_edge.text().strip()
            if edge and (not edge.isascii() or not edge.isdecimal() or len(edge) > 5):
                raise ValueError("长边上限请输入 1 到 16384 之间的整数，或留空。")
            options = FrameOptions(MODES[self.mode.currentText()], self.interval.text(),
                                   self.image_format.currentText().lower(), LAYOUTS[self.layout.currentText()],
                                   int(edge) if edge else None, self.workers.value())
        except ValueError as error:
            self.host.report_error(str(error))
            return
        destination = self.output.text() or self._choose_output()
        if not destination or not paths:
            return
        updates = self.updates

        def work(progress, stopped):
            return export_frames(paths, Path(destination), options, progress=progress, stopped=stopped, update=updates.put)

        def exported(result):
            for video in result.videos:
                self._apply_result(video)
            self._set_controls()

        if self._start_job("视频截帧", work, exported, notify=True):
            self._export_paths = paths
            self._previous_results = tuple(self.videos[path] for path in paths)
            for path in paths:
                self._apply_result(VideoResult(path, "pending"))
            self._set_controls()
            settings = {"video_output": destination, "video_layout": self.layout.currentText()}
            if any(self.host.settings.get(key) != value for key, value in settings.items()):
                self.host.settings.update(settings)
                try:
                    self.host.save_settings()
                except OSError:
                    pass

    def _start_job(self, name, work, done, *, notify=False):
        def complete(result):
            self._finish_job()
            done(result)

        if not self.host.start_job(name, work, complete, notify=notify, blocking=False):
            return False
        self._running = self.host.jobs.thread
        self._set_controls()
        self.timer.start()
        return True

    def _poll_results(self):
        for _ in range(350):
            try:
                result = self.updates.get_nowait()
            except Empty:
                if self.host.jobs.thread is not self._running:
                    for previous in self._previous_results:
                        if self.videos[previous.source].status in {"pending", "running"}:
                            self._apply_result(previous)
                    self._finish_job()
                    return
                break
            self._apply_result(result)
        self._set_controls()

    def _finish_job(self):
        self.timer.stop()
        self._running = None
        self._previous_results = ()
        self._export_paths = ()
        self.updates = SimpleQueue()
        self._set_controls()
