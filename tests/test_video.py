import subprocess
import time
import tkinter as tk
from threading import Event

from PIL import Image
import pytest


def _make_video(ffmpeg, path, *, long=False):
    if long:
        source = ["-f", "lavfi", "-i", "color=red:s=320x240:r=60:d=40"]
        data = None
    else:
        source = ["-f", "rawvideo", "-pixel_format", "rgb24", "-video_size", "40x24", "-framerate", "8", "-i", "pipe:0"]
        data = b"".join(bytes((index * 30, 0, 0)) * (40 * 24) for index in range(8))
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([ffmpeg, "-v", "error", *source, "-vf", "format=bgr0", "-c:v", "ffv1",
                    "-threads", "1", str(path)], input=data, check=True, timeout=30,
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return path


def test_video_sampling_uses_source_frames_and_preserves_previous_exports(tmp_path):
    from boxlens.video import FrameOptions, export_frames, ffmpeg_executable

    ffmpeg = ffmpeg_executable()
    source = _make_video(ffmpeg, tmp_path / "输入 %" / "同名 %.mkv")
    output = tmp_path / "输出 %"

    def sample(mode, interval):
        result, = export_frames([source], output, FrameOptions(mode, interval, "png", "flat")).videos
        assert result.status == "done", result.error
        assert result.frames == (3 if mode == "frames" else 5)

    sample("frames", "3")
    frame_files = set(output.glob("*.png"))
    sample("seconds", "0.2")
    second_files = set(output.glob("*.png")) - frame_files

    def red_values(paths):
        values = []
        for path in sorted(paths):
            with Image.open(path) as image:
                assert image.size == (40, 24)
                values.append(image.getpixel((0, 0))[0])
        return values

    assert red_values(frame_files) == [0, 90, 180]
    assert red_values(second_files) == [0, 60, 120, 150, 210]


def test_video_batch_isolates_invalid_sources_and_exports_distinct_video_folders(tmp_path):
    from boxlens.video import FrameOptions, export_frames, ffmpeg_executable

    ffmpeg = ffmpeg_executable()
    good = [_make_video(ffmpeg, tmp_path / folder / "same.mkv") for folder in ("a", "b")]
    bad = tmp_path / "bad.mp4"
    bad.write_bytes(b"invalid video")
    batch = export_frames([good[0], bad, good[1]], tmp_path / "images",
                          FrameOptions("frames", "4", "jpg", "per_video", max_edge=20, workers=2))
    assert [item.status for item in batch.videos] == ["done", "failed", "done"]
    first, failed, last = batch.videos
    assert first.output != last.output
    assert failed.error
    for result in (first, last):
        images = sorted(result.output.glob("*.jpg"))
        assert len(images) == result.frames == 2
        with Image.open(images[0]) as image:
            assert image.size == (20, 12)


def test_video_cancellation_keeps_complete_images_and_skips_remaining_videos(tmp_path):
    from boxlens.video import FrameOptions, export_frames, ffmpeg_executable

    ffmpeg = ffmpeg_executable()
    source = _make_video(ffmpeg, tmp_path / "long.mkv", long=True)
    queued = tmp_path / "queued.mp4"
    queued.touch()
    stop = Event()

    def progress(_done, _total, message):
        if message.startswith("已导出 ") and not message.startswith("已导出 0 张"):
            stop.set()

    batch = export_frames([source, queued], tmp_path / "output", FrameOptions("frames", "1", "png", workers=1),
                          progress=progress, stopped=stop.is_set)
    active, pending = batch.videos
    assert active.status == "cancelled"
    assert pending.status == "pending"
    images = list(active.output.iterdir())
    assert len(images) == active.frames > 0
    for path in images:
        with Image.open(path) as image:
            image.verify()


def test_video_import_deduplicates_overlapping_folders_and_filters_file_types(tmp_path):
    from boxlens.video import scan_videos

    nested = tmp_path / "nested"
    nested.mkdir()
    existing = nested / "one.MP4"
    added = nested / "two.mov"
    for path in (existing, added, tmp_path / "notes.txt"):
        path.touch()
    result = scan_videos([tmp_path, nested, added], existing=[existing])
    assert result.paths == (added,)


@pytest.mark.parametrize(("mode", "interval"), [("frames", "1.5"), ("seconds", "0"), ("seconds", "nan")])
def test_video_interval_must_match_sampling_mode(mode, interval):
    from boxlens.video import FrameOptions

    with pytest.raises(ValueError):
        FrameOptions(mode, interval)


def test_video_scan_cancels_during_folder_walk(tmp_path):
    from boxlens.data import Cancelled
    from boxlens.video import scan_videos

    (tmp_path / "clip.mp4").touch()
    checks = iter((False, True))
    with pytest.raises(Cancelled):
        scan_videos([tmp_path], stopped=lambda: next(checks))


@pytest.fixture
def video_window(tmp_path):
    from boxlens.ctk_ui.window import MainWindow

    try:
        app = MainWindow(state_root=tmp_path / "state")
    except tk.TclError as error:
        if "display" in str(error):
            pytest.skip(f"Tk display unavailable: {error}")
        raise
    try:
        yield app
    finally:
        app.destroy()


def test_video_frames_can_be_exported_from_navigation_without_a_dataset(video_window, tmp_path, monkeypatch):
    from boxlens.video import ffmpeg_executable

    window = video_window
    assert window.dataset is None
    source_dir = tmp_path / "videos"
    _make_video(ffmpeg_executable(), source_dir / "clip.mkv")
    destination = tmp_path / "frames"
    destination.mkdir()
    folders = iter([str(source_dir), str(destination)])
    monkeypatch.setattr("tkinter.filedialog.askdirectory", lambda **_: next(folders))

    window.geometry("1010x650")
    window.navigation["video"].invoke()
    page = window.pages["video"]
    window.update()
    for control in (page.open_output, page.choose_output, page.start, page.add_folder):
        assert control.winfo_ismapped()
        assert control.winfo_rooty() + control.winfo_height() <= page.winfo_rooty() + page.winfo_height()
    page.add_folder.invoke()
    _wait_for_job(window)
    page.choose_output.invoke()
    page.start.invoke()
    _wait_for_job(window)
    assert len(list(destination.rglob("*.jpg"))) == 1
    assert "1 张" in window.jobs.entries[0][2]
    assert window.jobs.entries[0][:2] == ("视频截帧", "已完成")


def _wait_for_job(window):
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        window.update()
        if not window.busy:
            return
        time.sleep(.015)
    pytest.fail("BoxLens job did not finish")
