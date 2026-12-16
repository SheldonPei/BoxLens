"""Scan local videos and export selected source frames with FFmpeg."""

from __future__ import annotations

import os
import re
import shutil
import stat
import subprocess
import tempfile
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from threading import Event, Lock, Thread
from uuid import uuid4

from .data import Cancelled


VIDEO_EXTENSIONS = tuple(sorted(
    ".mp4 .m4v .mov .mkv .webm .avi .wmv .flv .mpeg .mpg .ts .m2ts .mts .vob .3gp .3g2 "
    ".asf .ogv .rm .rmvb .f4v .mxf .dv".split()
))


def _not_stopped() -> bool:
    return False


@dataclass(frozen=True)
class FrameOptions:
    mode: str
    interval: str
    image_format: str = "jpg"
    layout: str = "per_video"
    max_edge: int | None = None
    workers: int = 2

    def __post_init__(self):
        value = self.interval.strip()
        if self.mode == "frames":
            if not re.fullmatch(r"[0-9]{1,9}", value) or int(value) < 1:
                raise ValueError("帧间隔请输入 1 到 999999999 之间的整数。")
        elif self.mode == "seconds":
            if not re.fullmatch(r"[0-9]{1,9}(?:\.[0-9]{1,6})?|\.[0-9]{1,6}", value) or Decimal(value) <= 0:
                raise ValueError("秒间隔必须大于 0，最多保留 6 位小数。")
        else:
            raise ValueError("请选择按秒或按帧。")
        if self.image_format not in {"jpg", "png"} or self.layout not in {"flat", "per_video"}:
            raise ValueError("请选择有效的图片格式和保存方式。")
        if self.max_edge is not None and not 1 <= self.max_edge <= 16384:
            raise ValueError("长边上限请输入 1 到 16384 之间的整数，或留空。")
        if not 1 <= self.workers <= 4:
            raise ValueError("并发视频数须在 1 到 4 之间。")
        object.__setattr__(self, "interval", format(Decimal(value).normalize(), "f"))


@dataclass(frozen=True)
class VideoScan:
    paths: tuple[Path, ...]
    inaccessible: int


def scan_videos(inputs: Iterable[Path], *, existing: Iterable[Path] = (), stopped=_not_stopped) -> VideoScan:
    seen = set(existing)
    found = []
    inaccessible = 0

    def check_cancelled():
        if stopped():
            raise Cancelled("已取消导入视频。")

    def on_error(_error):
        nonlocal inaccessible
        inaccessible += 1

    def add(path):
        if path.suffix.lower() in VIDEO_EXTENSIONS:
            path = path.resolve(strict=True)
            if path not in seen and stat.S_ISREG(path.stat().st_mode):
                seen.add(path)
                found.append(path)

    for path in inputs:
        check_cancelled()
        try:
            path = path.resolve(strict=True)
            if not path.is_dir():
                add(path)
                continue
            for root, dirs, files in os.walk(path, onerror=on_error):
                check_cancelled()
                root = Path(root)
                if os.name == "nt":
                    # os.walk can otherwise traverse Windows junctions, including cycles.
                    allowed = []
                    for directory in dirs:
                        try:
                            if not (root / directory).lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                                allowed.append(directory)
                        except OSError as error:
                            on_error(error)
                    dirs[:] = allowed
                dirs.sort(key=str.casefold)
                for name in sorted(files, key=str.casefold):
                    check_cancelled()
                    try:
                        add(root / name)
                    except (OSError, RuntimeError) as error:
                        on_error(error)
        except Cancelled:
            raise
        except (OSError, RuntimeError) as error:
            on_error(error)
    return VideoScan(tuple(found), inaccessible)


@dataclass(frozen=True)
class VideoResult:
    source: Path
    status: str
    frames: int = 0
    output: Path | None = None
    error: str = ""


@dataclass(frozen=True)
class FrameExport:
    videos: tuple[VideoResult, ...]

    @property
    def summary(self) -> str:
        totals = {state: 0 for state in ("done", "failed", "cancelled", "pending")}
        frames = 0
        for video in self.videos:
            totals[video.status] += 1
            frames += video.frames
        parts = [f"已导出 {frames:,} 张", f"完成 {totals['done']:,} 个视频"]
        for state, name in (("failed", "失败"), ("cancelled", "取消"), ("pending", "未处理")):
            if totals[state]:
                parts.append(f"{name} {totals[state]:,} 个")
        return " · ".join(parts)

    @property
    def status(self) -> str:
        states = {video.status for video in self.videos}
        if states & {"cancelled", "pending"}:
            return "已取消"
        if "failed" in states:
            return "部分完成" if "done" in states else "失败"
        return "已完成"


def ffmpeg_executable() -> str:
    try:
        from imageio_ffmpeg import get_ffmpeg_exe

        value = get_ffmpeg_exe()
    except (ImportError, RuntimeError):
        value = "ffmpeg"
    executable = shutil.which(value)
    if executable:
        return str(Path(executable).absolute())
    raise FileNotFoundError("找不到 FFmpeg。请重新安装 BoxLens，或将 ffmpeg 加到 PATH。")


def _arguments(ffmpeg, source, options, prefix):
    interval = options.interval
    if options.mode == "frames":
        filters = [f"select='not(mod(n,{interval}))'"]
    else:
        # A gap may skip sampling points, but never creates repeated images.
        bucket = f"floor(({{}}+1e-9)/{interval})".format
        filters = ["setpts=PTS-STARTPTS",
                   f"select='isnan(prev_selected_t)+gt({bucket('t')},{bucket('prev_selected_t')})'"]
    if options.max_edge is not None:
        scale = f"min(1,{options.max_edge}/max(iw,ih))"
        filters.append(f"scale=w='max(1,floor(iw*{scale}))':h='max(1,floor(ih*{scale}))'")
    encoding = (["-c:v", "png", "-compression_level", "3"] if options.image_format == "png"
                else ["-c:v", "mjpeg", "-q:v", "2", "-pix_fmt", "yuvj444p"])
    threads = min(4, max(1, (os.cpu_count() or 2) // options.workers))
    pattern = f"./{prefix.replace('%', '%%')}%08d.{options.image_format}"
    return [ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-nostats", "-xerror",
            "-progress", "pipe:1", "-stats_period", "0.15", "-filter_threads", "1",
            "-threads", str(threads), "-i", str(source), "-map", "0:V:0", "-an", "-sn", "-dn",
            "-vf", ",".join(filters), "-fps_mode", "passthrough", *encoding, "-threads", "1",
            "-f", "image2", "-atomic_writing", "1", "-start_number", "1", pattern]


def _recover_count(output, prefix, extension):
    def image(number):
        return output / f"{prefix}{number:08d}.{extension}"

    # image2 writes and renames in sequence, so only the next image can be unfinished.
    last, upper = 0, 1
    while image(upper).is_file():
        last, upper = upper, upper * 2
    while last + 1 < upper:
        middle = (last + upper) // 2
        if image(middle).is_file():
            last = middle
        else:
            upper = middle
    unfinished = image(upper)
    unfinished.with_name(unfinished.name + ".tmp").unlink(missing_ok=True)
    return last


def _extract(ffmpeg, source, root, options, stopped, progress):
    output = None
    count, returncode = 0, -1
    error = ""
    finished, interrupted = Event(), Event()
    try:
        if stopped():
            return VideoResult(source, "cancelled")
        stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", source.stem[:48]).rstrip(" .") or "视频"
        if options.layout == "flat":
            output, prefix = root, f"{stem}_{uuid4().hex[:16]}_"
        else:
            output = Path(tempfile.mkdtemp(prefix=f"{stem}_", dir=root))
            prefix = "frame_"
        with tempfile.TemporaryFile() as stderr:
            with subprocess.Popen(_arguments(ffmpeg, source.absolute(), options, prefix), cwd=output,
                                  stdout=subprocess.PIPE, stderr=stderr, stdin=subprocess.DEVNULL,
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as process:
                def watch_cancel():
                    while not finished.wait(.05):
                        if stopped():
                            if process.poll() is None:
                                interrupted.set()
                                try:
                                    process.kill()
                                except OSError:
                                    pass
                            return

                watch = Thread(target=watch_cancel, name="BoxLens FFmpeg cancel", daemon=True)
                watch.start()
                try:
                    for line in process.stdout:
                        if line.startswith(b"frame="):
                            count = int(line.partition(b"=")[2])
                            progress(count)
                    returncode = process.wait()
                finally:
                    finished.set()
                    watch.join()
                    if process.poll() is None:
                        process.kill()
            stderr.seek(max(0, stderr.seek(0, os.SEEK_END) - 4000))
            error = stderr.read().decode("utf-8", errors="replace").strip()
    except (OSError, ValueError) as failure:
        error = str(failure)

    if returncode == 0 and count > 0:
        return VideoResult(source, "done", count, output)
    if output is not None:
        try:
            count = _recover_count(output, prefix, options.image_format)
        except OSError:
            pass
        if not count and options.layout == "per_video":
            try:
                output.rmdir()
                output = None
            except OSError:
                pass
    if interrupted.is_set():
        return VideoResult(source, "cancelled", count, output)
    return VideoResult(source, "failed", count, output, error or "视频中没有可导出的画面。")


def export_frames(paths: Iterable[Path], root: Path, options: FrameOptions, *,
                  progress: Callable[[int, int, str], None] | None = None, stopped=_not_stopped,
                  update: Callable[[VideoResult], None] | None = None) -> FrameExport:
    results = [VideoResult(path, "pending") for path in paths]
    if not results or stopped():
        return FrameExport(tuple(results))
    ffmpeg = ffmpeg_executable()
    root = root.absolute()
    root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryFile(dir=root):
        pass

    lock = Lock()
    tasks = iter(enumerate(results))
    completed = total_frames = 0

    def report():
        if progress:
            progress(completed, len(results), f"已导出 {total_frames:,} 张")

    def worker():
        nonlocal completed, total_frames
        while True:
            with lock:
                task = None if stopped() else next(tasks, None)
            if task is None:
                return
            index, pending = task
            if update:
                update(VideoResult(pending.source, "running"))
            current = 0

            def report_video(count):
                nonlocal current, total_frames
                with lock:
                    total_frames += count - current
                    current = count
                    report()

            result = _extract(ffmpeg, pending.source, root, options, stopped, report_video)
            with lock:
                results[index] = result
                completed += 1
                total_frames += result.frames - current
                report()
            if update:
                update(result)

    report()
    with ThreadPoolExecutor(max_workers=min(options.workers, len(results)), thread_name_prefix="BoxLens video") as pool:
        tasks_running = [pool.submit(worker) for _ in range(min(options.workers, len(results)))]
        for task in tasks_running:
            task.result()
    return FrameExport(tuple(results))
