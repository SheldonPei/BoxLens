"""On-demand video thumbnails and chapter seeking without blocking Qt."""

from pathlib import Path
import re

from PyQt6.QtCore import QProcess, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QPixmap
from PyQt6.QtWidgets import QComboBox, QSlider, QWidget

from ..video import ffmpeg_executable
from .common import column, row, text_label


_DURATION = re.compile(r"Duration:\s+(\d+):(\d+):(\d+(?:\.\d+)?)")
_FPS = re.compile(r"\b(\d+(?:\.\d+)?) fps\b")
_CHAPTER = re.compile(r"(?ms)^\s+Chapter #\S+: start (\d+(?:\.\d+)?),[^\n]*\n"
                      r"(.*?)(?=^\s+(?:Chapter #|Stream #)|^Output #|\Z)")
_TITLE = re.compile(r"(?m)^\s+title\s*:\s*([^\n]+)")
_STEPS = 1000


def _timecode(seconds):
    minutes, remainder = divmod(round(seconds * 100), 6000)
    hours, minutes = divmod(minutes, 60)
    minutes_text = f"{hours}:{minutes:02}" if hours else f"{minutes:02}"
    return f"{minutes_text}:{remainder / 100:05.2f}"


class _SeekSlider(QSlider):
    scrubbed = pyqtSignal(int)

    def __init__(self):
        super().__init__(Qt.Orientation.Horizontal)
        self.setRange(0, _STEPS)
        self.setMouseTracking(True)
        self.setAccessibleName("视频预览时间")

    def mouseMoveEvent(self, event):
        super().mouseMoveEvent(event)
        if not self.isSliderDown():
            position = event.position().x() / max(self.width() - 1, 1)
            if self.invertedAppearance() ^ (self.layoutDirection() == Qt.LayoutDirection.RightToLeft):
                position = 1 - position
            self.scrubbed.emit(round(max(0, min(1, position)) * self.maximum()))

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.scrubbed.emit(self.value())


class VideoPreview(QWidget):
    def __init__(self):
        super().__init__()
        self.source = self._pending = self._active = None
        self._generation = 0
        self._shown_ms = None
        self._duration = self._last_seek = 0.0
        self._executable = None
        self._output = bytearray()
        self._metadata = bytearray()
        self._failure = ""
        self.process = QProcess(self)
        self.process.readyReadStandardOutput.connect(lambda: self._read(self.process.readAllStandardOutput, self._output))
        self.process.readyReadStandardError.connect(lambda: self._read(self.process.readAllStandardError, self._metadata))
        self.process.finished.connect(self._finished)
        self.process.errorOccurred.connect(self._failed_to_start)
        self.throttle = QTimer(self, interval=80, singleShot=True)
        self.throttle.timeout.connect(self._dispatch)
        self.timeout = QTimer(self, interval=6000, singleShot=True)
        self.timeout.timeout.connect(lambda: self._terminate("预览超时。"))

        layout = column(self, spacing=4)
        self.picture = text_label("正在读首帧…", "muted", wrap=True)
        self.picture.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.picture.setFixedHeight(112)
        self.picture.setAccessibleName("视频帧预览")
        layout.addWidget(self.picture)
        timeline = row()
        self.slider = _SeekSlider()
        self.slider.valueChanged.connect(self._seek)
        self.slider.scrubbed.connect(self._seek)
        self.caption = text_label("", "caption")
        self.caption.setMinimumWidth(104)
        self.caption.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        timeline.addWidget(self.slider, 1)
        timeline.addWidget(self.caption)
        layout.addLayout(timeline)
        self.chapters = QComboBox()
        self.chapters.setAccessibleName("视频章节")
        self.chapters.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.chapters.currentIndexChanged.connect(self._chapter_selected)
        self.chapters.hide()
        layout.addWidget(self.chapters)
        self.status = text_label("", "caption")
        self.status.hide()
        layout.addWidget(self.status)
        self.hide()

    def open(self, source: Path):
        self.stop()
        self.source = source
        self._shown_ms = None
        self._duration = self._last_seek = 0.0
        self.slider.setEnabled(False)
        self.slider.setValue(0)
        self.chapters.clear()
        self.chapters.hide()
        self.caption.clear()
        self.status.hide()
        self.picture.setText("正在读首帧…")
        self.show()
        self._pending = 0, True
        self._schedule()

    def stop(self):
        self.source = self._pending = None
        self._generation += 1
        self.throttle.stop()
        if self._active is not None:
            self.process.kill()

    def hideEvent(self, event):
        self.stop()
        super().hideEvent(event)

    def _chapter_selected(self, index):
        if index > 0 and self._last_seek:
            position = round(_STEPS * self.chapters.itemData(index) / self._last_seek)
            self.slider.setValue(min(_STEPS, position))

    def _seek(self, position):
        if self.source is None or not self._last_seek:
            return
        actual_ms = round((position / _STEPS) * self._last_seek * 1000)
        self.caption.setText(f"{_timecode(actual_ms / 1000)} / {_timecode(self._duration)}")
        if self._active is not None and self._active[:2] == (self._generation, actual_ms):
            self._pending = None
            return
        self._pending = (actual_ms, False) if actual_ms != self._shown_ms or self._active else None
        self._schedule()

    def _schedule(self):
        if self._pending is not None and self._active is None and not self.throttle.isActive():
            self.throttle.start()

    def _dispatch(self):
        if self.source is None or self._pending is None or self._active is not None:
            return
        if self._executable is None:
            try:
                self._executable = ffmpeg_executable()
            except OSError as error:
                self.picture.setText(str(error))
                self._pending = None
                return
        milliseconds, probe = self._pending
        self._pending = None
        self._active = self._generation, milliseconds, probe
        self._output.clear()
        self._metadata.clear()
        self._failure = ""
        self.timeout.start()
        self.process.start(self._executable, [
            "-hide_banner", "-nostdin", "-nostats", "-loglevel", "info" if probe else "error",
            "-protocol_whitelist", "file,pipe", "-filter_threads", "1", "-threads", "1",
            "-ss", f"{milliseconds / 1000:.3f}", "-i", str(self.source), "-map", "0:V:0",
            "-frames:v", "1", "-vf", "scale=480:270:force_original_aspect_ratio=decrease",
            "-c:v", "png", "-threads", "1", "-f", "image2pipe", "pipe:1",
        ])

    def _read(self, reader, target):
        chunk = reader()
        if len(target) + len(chunk) > 1_048_576:
            self._terminate("视频预览超出缓冲区。")
        else:
            target.extend(bytes(chunk))

    def _terminate(self, message):
        self._failure = message
        self.process.kill()

    def _failed_to_start(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self._failure = "无法启动 FFmpeg 预览。"
            self._finished(1)

    def _finished(self, code, *_):
        self.timeout.stop()
        self._read(self.process.readAllStandardOutput, self._output)
        self._read(self.process.readAllStandardError, self._metadata)
        active = self._active
        self._active = None
        if active is not None and active[0] == self._generation:
            _, milliseconds, probe = active
            if probe:
                self._set_metadata(self._metadata.decode("utf-8", errors="replace"))
            if self._pending is None or self._pending[0] == milliseconds:
                picture = QPixmap()
                if code == 0 and picture.loadFromData(bytes(self._output), "PNG"):
                    self._shown_ms = milliseconds
                    self.picture.setPixmap(picture.scaled(QSize(360, 112), Qt.AspectRatioMode.KeepAspectRatio,
                                                         Qt.TransformationMode.SmoothTransformation))
                    self.status.hide()
                else:
                    message = self._failure or "此时间点无可预览画面。"
                    if self._shown_ms is None:
                        self.picture.setText(message)
                    else:
                        self.status.setText(message)
                        self.status.show()
        self._schedule()

    def _set_metadata(self, metadata):
        duration = _DURATION.search(metadata)
        if not duration:
            self.caption.setText("时长未知")
            return
        hours, minutes, seconds = map(float, duration.groups())
        self._duration = hours * 3600 + minutes * 60 + seconds
        fps = _FPS.search(metadata)
        last_gap = 1 / max(.1, float(fps[1])) if fps else .1
        self._last_seek = max(0, self._duration - last_gap)
        self.slider.setEnabled(self._last_seek > 0)
        self.caption.setText(f"{_timecode(0)} / {_timecode(self._duration)}")
        self.chapters.addItem("跳到章节…")
        for number, chapter in enumerate(_CHAPTER.finditer(metadata), 1):
            when = float(chapter[1])
            name = _TITLE.search(chapter[2])
            title = name[1].strip() if name else f"章节 {number}"
            self.chapters.addItem(f"{_timecode(when)} · {title}", when)
        self.chapters.setVisible(self.chapters.count() > 1 and self._last_seek > 0)
