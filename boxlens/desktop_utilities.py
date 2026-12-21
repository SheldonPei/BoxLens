"""Video, runtime diagnostics, and release operations for the desktop bridge."""

from __future__ import annotations

from base64 import b64encode
from dataclasses import asdict
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
from time import monotonic

from . import __version__
from .data import Cancelled
from .environment import check_environment
from .github import DEFAULT_UPDATE_REPOSITORY, ModelAsset, check_update, download_model, list_models, parse_repository
from .video import FrameOptions, export_frames, ffmpeg_executable, scan_videos


_DURATION = re.compile(r"Duration:\s+(\d+):(\d+):(\d+(?:\.\d+)?)")
_FPS = re.compile(r"\b(\d+(?:\.\d+)?) fps\b")
_CHAPTER = re.compile(r"(?ms)^\s+Chapter #\S+: start (\d+(?:\.\d+)?),[^\n]*\n"
                      r"(.*?)(?=^\s+(?:Chapter #|Stream #)|^Output #|\Z)")
_TITLE = re.compile(r"(?m)^\s+title\s*:\s*([^\n]+)")


def _progress(emit):
    def report(done, total, message):
        emit({"done": done, "total": total, "message": message})

    return report


def _video_scan(args, emit, cancelled):
    emit({"message": "正在查找视频文件…"})
    return scan_videos(
        map(Path, args["paths"]),
        existing=map(Path, args.get("existing", ())),
        stopped=cancelled,
    )


def _video_export(args, emit, cancelled):
    def update(video):
        emit({"kind": "video", "video": asdict(video)})

    result = export_frames(
        map(Path, args["paths"]),
        Path(args["directory"]),
        FrameOptions(**args["options"]),
        progress=_progress(emit),
        stopped=cancelled,
        update=update,
    )
    return {"videos": result.videos, "summary": result.summary, "status": result.status}


def _video_preview(args, _emit, cancelled):
    if cancelled():
        raise Cancelled("视频预览已取消。")
    path = Path(args["path"]).resolve(strict=True)
    seconds = float(args.get("seconds", 0))
    if not path.is_file() or not math.isfinite(seconds) or seconds < 0:
        raise ValueError("请指定有效的视频和播放位置。")
    command = [
        ffmpeg_executable(), "-hide_banner", "-loglevel", "info", "-nostdin",
        "-protocol_whitelist", "file,pipe", "-ss", f"{seconds:.3f}", "-threads", "2",
        "-filter_threads", "1", "-i", str(path), "-map", "0:V:0", "-an", "-sn",
        "-frames:v", "1", "-vf", "scale=w='min(960,iw)':h='min(540,ih)':force_original_aspect_ratio=decrease",
        "-f", "image2pipe", "-c:v", "mjpeg", "-q:v", "4", "-threads", "1", "pipe:1",
    ]
    with subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as process:
        deadline = monotonic() + 8
        try:
            while True:
                if cancelled():
                    raise Cancelled("视频预览已取消。")
                if monotonic() >= deadline:
                    raise TimeoutError("读取视频预览超时。")
                try:
                    image, metadata = process.communicate(timeout=0.15)
                    break
                except subprocess.TimeoutExpired:
                    continue
        finally:
            if process.poll() is None:
                process.kill()
                process.communicate()
    if not image or process.returncode:
        raise ValueError("无法解码该位置的视频画面。")
    info = metadata.decode("utf-8", errors="replace").partition("Output #")[0]
    duration = _DURATION.search(info)
    fps = _FPS.search(info)
    chapters = []
    for index, match in enumerate(_CHAPTER.finditer(info), 1):
        title = _TITLE.search(match[2])
        chapters.append({"seconds": float(match[1]), "title": title[1].strip() if title else f"章节 {index}"})
    return {
        "image": b64encode(image).decode("ascii"),
        "duration": int(duration[1]) * 3600 + int(duration[2]) * 60 + float(duration[3]) if duration else None,
        "fps": float(fps[1]) if fps else None,
        "chapters": chapters,
    }


def _environment(_args, emit, cancelled):
    return {"rows": check_environment(progress=_progress(emit), cancelled=cancelled)}


def _model_key(model):
    # Keep receipts from the previous desktop app usable after migration.
    identity = [model.repository.lower(), model.asset_id, model.updated, model.digest, model.size]
    return hashlib.sha256(json.dumps(identity).encode()).hexdigest()


def _models_list(args, emit, cancelled):
    repository = parse_repository(args["repository"])
    models = list_models(repository, progress=_progress(emit), cancelled=cancelled)
    return {"repository": repository, "items": [{**asdict(model), "key": _model_key(model)} for model in models]}


def _asset(args):
    return ModelAsset(**{name: args["model"][name] for name in ModelAsset.__dataclass_fields__})


def _models_download(args, emit, cancelled):
    model = _asset(args)
    path = download_model(model, args["directory"], progress=_progress(emit), cancelled=cancelled)
    return {"key": _model_key(model), "path": path, "mtime": str(path.stat().st_mtime_ns)}


def _models_local(args, _emit, _cancelled):
    model = _asset(args)
    receipt = args["receipt"]
    try:
        path = Path(receipt["path"])
        metadata = path.stat()
        if (path.is_file() and path.name == model.name and metadata.st_size == model.size
                and str(metadata.st_mtime_ns) == receipt["mtime"]):
            return {"path": path}
    except (KeyError, TypeError, ValueError, OSError):
        pass
    return {"path": None}


def _settings_defaults(_args, _emit, _cancelled):
    path = Path(os.getenv("LOCALAPPDATA") or Path.home()) / "BoxLens" / "BoxLens" / "settings.json"
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        loaded = {}
    if not isinstance(loaded, dict):
        loaded = {}
    receipt_data = loaded.get("model_downloads")
    receipts = {}
    if isinstance(receipt_data, dict):
        receipts = {
            key: {"path": value[0], "mtime": str(value[1])}
            for key, value in receipt_data.items()
            if isinstance(value, list) and len(value) == 2 and isinstance(value[0], str) and type(value[1]) is int
        }
    layout = loaded.get("video_layout")
    return {
        "version": __version__,
        "updateRepository": DEFAULT_UPDATE_REPOSITORY,
        "modelRepository": loaded.get("model_repository") or "",
        "modelDirectory": loaded.get("model_directory") or str(Path.home() / "Downloads"),
        "includePrereleases": bool(loaded.get("include_prereleases", False)),
        "videoDirectory": loaded.get("video_output") or "",
        "videoLayout": "flat" if layout == "全部放在同一文件夹" else "per_video",
        "receipts": receipts,
    }


def _settings_repository(args, _emit, _cancelled):
    value = args["repository"].strip()
    return {"repository": parse_repository(value) if value else ""}


def _settings_update(args, emit, cancelled):
    update = check_update(DEFAULT_UPDATE_REPOSITORY, include_prereleases=args.get("includePrereleases") is True,
                          progress=_progress(emit), cancelled=cancelled)
    return {"repository": DEFAULT_UPDATE_REPOSITORY, "update": update}


COMMANDS = {
    "video.scan": _video_scan,
    "video.export": _video_export,
    "video.preview": _video_preview,
    "environment.check": _environment,
    "models.list": _models_list,
    "models.download": _models_download,
    "models.local": _models_local,
    "settings.defaults": _settings_defaults,
    "settings.repository": _settings_repository,
    "settings.update": _settings_update,
}
