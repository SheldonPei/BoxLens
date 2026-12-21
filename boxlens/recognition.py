"""Run a local YOLO checkpoint on independent images and live input sources."""

from __future__ import annotations

from collections import deque
from collections.abc import Callable, Iterable, Iterator, Mapping
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import dataclass
from functools import lru_cache
from math import isfinite
import os
from pathlib import Path
from threading import Condition, Event, Lock, Thread
from time import perf_counter
from urllib.parse import urlsplit

from PIL import Image, ImageDraw, ImageFont, ImageGrab, ImageOps

from .data import image_signature
from .recognition_device import resolve_recognition_device


IMAGE_EXTENSIONS = (".bmp", ".jpeg", ".jpg", ".png", ".tif", ".tiff", ".webp")
_COLORS = ((40, 115, 235), (28, 150, 90), (202, 108, 16), (155, 86, 230),
           (13, 141, 162), (191, 57, 92), (94, 130, 26), (157, 117, 16))
_CAPTURE_NAMES = {"video": "视频", "camera": "摄像头", "stream": "视频流"}
_STREAM_TIMEOUT_MS = 5000
_PREVIEW_SIZE = (1280, 800)
_STOP_CHECK_INTERVAL = .025


@dataclass(frozen=True)
class RecognitionOptions:
    mode: str = "auto"
    confidence: float = .25
    iou: float = .45
    image_size: int = 640
    max_detections: int = 300
    device: str = "auto"
    workers: int = 4

    def __post_init__(self):
        if self.mode not in {"auto", "detect", "segment"}:
            raise ValueError("识别模式请选择 auto、detect 或 segment。")
        if not 0 <= self.confidence <= 1 or not 0 <= self.iou <= 1:
            raise ValueError("置信度和 IoU 阈值必须在 0 到 1 之间。")
        if type(self.image_size) is not int or self.image_size < 1:
            raise ValueError("输入尺寸必须是正整数。")
        if type(self.max_detections) is not int or self.max_detections < 1:
            raise ValueError("最大检测数必须是正整数。")
        if self.device not in {"auto", "cpu", "cuda", "cuda:0"}:
            raise ValueError("设备请选择 auto、cpu 或 cuda:0。")
        if type(self.workers) is not int or not 1 <= self.workers <= 8:
            raise ValueError("图片处理线程数须在 1 到 8 之间。")


@dataclass(frozen=True)
class Detection:
    class_id: int
    label: str
    confidence: float
    bounds: tuple[float, float, float, float]
    polygon: tuple[tuple[float, float], ...] | None = None


@dataclass(frozen=True)
class ImageResult:
    path: Path
    thumbnail: Image.Image | None
    detections: tuple[Detection, ...]
    elapsed_ms: float
    error: str | None = None
    device: str = ""
    signature: str = ""

    def open_image(self) -> Image.Image:
        if self.error:
            raise ValueError(self.error)
        if self.signature and image_signature(self.path) != self.signature:
            raise ValueError("图片已变化，请重新识别。")
        with _read_image(self.path) as image:
            if self.signature and image_signature(self.path) != self.signature:
                raise ValueError("图片已变化，请重新识别。")
            return _render(image, self.detections)


@dataclass(frozen=True)
class LiveFrame:
    image: Image.Image
    elapsed_ms: float
    detections: tuple[Detection, ...]
    device: str = ""
    index: int = 0
    total: int = 0


def _load_yolo(path):
    os.environ["YOLO_OFFLINE"] = "true"
    os.environ["YOLO_AUTOINSTALL"] = "false"
    try:
        from ultralytics import YOLO
    except (ImportError, OSError) as error:
        raise RuntimeError("无法导入 AI 推理组件，请安装项目的 AI 依赖并重启程序。") from error
    try:
        return YOLO(str(path))
    except Exception as error:
        raise RuntimeError(f"无法加载模型 {path.name}：{error}") from error


def _require_cv2():
    try:
        import cv2
    except (ImportError, OSError) as error:
        raise RuntimeError("读取视频、摄像头和视频流需要 OpenCV，请安装项目的 AI 依赖。") from error
    return cv2


def validate_stream_url(url: str) -> str:
    cleaned = url.strip() if isinstance(url, str) else ""
    try:
        parts = urlsplit(cleaned)
        hostname, _port = parts.hostname, parts.port
    except ValueError:
        raise ValueError("请输入有效的 RTSP 或 HTTP 视频流地址。") from None
    if (not hostname or parts.scheme not in {"rtsp", "rtsps", "http", "https"}
            or any(character.isspace() or ord(character) < 32 for character in cleaned)):
        raise ValueError("请输入有效的 RTSP 或 HTTP 视频流地址。")
    return cleaned


class RecognitionModel:
    def __init__(self, path: Path | str):
        self.path = Path(path).expanduser().resolve()
        if self.path.suffix.lower() != ".pt" or not self.path.is_file():
            raise ValueError("请选择已存在的 Ultralytics YOLO .pt 模型文件。")
        started = perf_counter()
        self._model = _load_yolo(self.path)
        self.task = self._model.task
        if self.task not in {"detect", "segment"}:
            raise ValueError(f"模型任务为 {self.task}，请选择 detect 或 segment 模型。")
        names = self._model.names
        entries = names.items() if isinstance(names, Mapping) else enumerate(names)
        self.names = {int(class_id): str(name) for class_id, name in entries}
        self.load_elapsed_ms = (perf_counter() - started) * 1000
        self._lock = Lock()
        self._predictor_device = None

    def _show_masks(self, options):
        if options.mode == "segment" and self.task != "segment":
            raise ValueError("segment 模式需要分割模型。")
        return self.task == "segment" and options.mode != "detect"

    def _predict(self, image, options, show_masks, cancelled, device):
        with self._lock:
            if cancelled():
                return None
            if device != self._predictor_device and getattr(self._model, "predictor", None) is not None:
                self._model.predictor = None
            started = perf_counter()
            result, = self._model.predict(
                source=image, conf=options.confidence, iou=options.iou, imgsz=options.image_size,
                max_det=options.max_detections, device=device, verbose=False, save=False,
            )
            elapsed = (perf_counter() - started) * 1000
            predictor = getattr(self._model, "predictor", None)
            actual_device = getattr(predictor, "device", None) or getattr(self._model, "device", None)
            self._predictor_device = device
            detections = _unpack_detections(result, self.names, show_masks)
        return detections, elapsed, str(actual_device or device)

    def batch_images(
        self, paths: Iterable[Path | str], options: RecognitionOptions, cancelled: Callable[[], bool],
    ) -> Iterator[ImageResult]:
        show_masks = self._show_masks(options)
        if cancelled():
            return
        device = resolve_recognition_device(options.device)
        images = iter(paths)
        pending = deque()

        def enqueue(executor):
            path = next(images, None)
            if path is not None and not cancelled():
                path = Path(path)
                pending.append((path, perf_counter(), executor.submit(_decode_batch_image, path)))

        # Decode a bounded number of inputs concurrently and keep inference in the selection order.
        with ThreadPoolExecutor(max_workers=options.workers, thread_name_prefix="BoxLens image") as executor:
            try:
                for _ in range(options.workers):
                    enqueue(executor)
                while pending and not cancelled():
                    path, started, future = pending.popleft()
                    try:
                        signature, image = future.result()
                        with image:
                            prediction = self._predict(image, options, show_masks, cancelled, device)
                            if prediction is None:
                                return
                            detections, elapsed, actual_device = prediction
                            if image_signature(path) != signature:
                                raise ValueError("图片在识别期间发生变化，请重新识别。")
                            thumbnail = _render(image, detections, (320, 240))
                        result = ImageResult(path, thumbnail, detections, elapsed,
                                             device=actual_device, signature=signature)
                    except Exception as error:
                        result = ImageResult(path, None, (), (perf_counter() - started) * 1000,
                                             error=str(error) or type(error).__name__)
                    yield result
                    enqueue(executor)
            finally:
                for _, _, future in pending:
                    future.cancel()

    def live_frames(
        self, kind: str, source: Path | str | int | None, options: RecognitionOptions,
        cancelled: Callable[[], bool], *, preview: Callable[[Image.Image], None] | None = None,
    ) -> Iterator[LiveFrame]:
        """Infer on current frames while capture independently publishes raw previews."""
        show_masks = self._show_masks(options)
        if cancelled():
            return
        device = resolve_recognition_device(options.device)
        with closing(_latest_images(kind, source, cancelled, preview)) as frames:
            for image, index, total in frames:
                with image:
                    prediction = self._predict(image, options, show_masks, cancelled, device)
                    if prediction is None or cancelled():
                        return
                    detections, elapsed, actual_device = prediction
                    painted = _render(image, detections, _PREVIEW_SIZE)
                yield LiveFrame(painted, elapsed, detections, actual_device, index, total)


def _read_image(path):
    with Image.open(path) as image:
        with ImageOps.exif_transpose(image) as oriented:
            return oriented.convert("RGB")


def _decode_batch_image(path):
    signature = image_signature(path)
    return signature, _read_image(path)


def _unpack_detections(result, names, show_masks):
    boxes = result.boxes
    if boxes is None:
        raise ValueError("模型未输出矩形检测框。")
    masks = getattr(result, "masks", None) if show_masks else None
    polygons = masks.xy if masks is not None else ()
    detections = []
    for index, (bounds, class_id, score) in enumerate(zip(
        boxes.xyxy.tolist(), boxes.cls.tolist(), boxes.conf.tolist(), strict=True,
    )):
        if (not isfinite(class_id) or not float(class_id).is_integer() or not 0 <= score <= 1
                or not all(isfinite(value) for value in bounds)):
            continue
        x1, y1, x2, y2 = bounds
        if x1 >= x2 or y1 >= y2:
            continue
        polygon = ()
        if index < len(polygons):
            polygon = tuple((float(x), float(y)) for x, y in polygons[index] if isfinite(x) and isfinite(y))
        class_id = int(class_id)
        detections.append(Detection(class_id, names.get(class_id, f"class {class_id}"),
                                    float(score), (x1, y1, x2, y2), polygon if len(polygon) >= 3 else None))
    return tuple(detections)


@lru_cache(maxsize=16)
def _label_font(size):
    windows = Path(os.environ.get("SystemRoot", "C:/Windows")) / "Fonts"
    candidates = (windows / "msyh.ttc", windows / "simsun.ttc",
                  Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"))
    for path in candidates:
        try:
            return ImageFont.truetype(str(path), size), True
        except OSError:
            continue
    return ImageFont.load_default(size=size), False


def _render(image, detections, limit=None):
    output = image.convert("RGB")
    if limit:
        output.thumbnail(limit, Image.Resampling.LANCZOS)
    if not detections:
        return output
    scale_x, scale_y = output.width / image.width, output.height / image.height

    def point(x, y):
        return (max(0, min(output.width - 1, round(x * scale_x))),
                max(0, min(output.height - 1, round(y * scale_y))))

    draw = ImageDraw.Draw(output, "RGBA")
    width = max(1, min(8, round(max(output.size) / 420)))
    font, unicode_labels = _label_font(max(10, min(30, round(max(output.size) / 55))))
    marks = []
    for item in detections:
        color = _COLORS[item.class_id % len(_COLORS)]
        x1, y1, x2, y2 = item.bounds
        bounds = (*point(x1, y1), *point(x2, y2))
        if item.polygon:
            draw.polygon([point(x, y) for x, y in item.polygon], fill=(*color, 74), outline=color + (255,))
        marks.append((item, color, bounds))
    for item, color, bounds in marks:
        draw.rectangle(bounds, outline=color + (255,), width=width)
        class_name = item.label if unicode_labels or item.label.isascii() else f"class {item.class_id}"
        text = f"{class_name} {item.confidence:.2f}"
        text_width, text_height = round(font.getlength(text)) + 6, font.size + 4
        x1, y1, _, _ = bounds
        x = max(0, min(x1, output.width - text_width))
        y = max(0, y1 - text_height)
        draw.rectangle((x, y, x + text_width, y + text_height), fill=color + (255,))
        draw.text((x + 3, y + text_height / 2), text, font=font, fill="white", anchor="lm")
    return output


def _latest_images(kind, source, cancelled, preview):
    stop = Event()
    ready = Condition()
    pending = failure = None
    finished = False

    def stopping():
        return stop.is_set() or cancelled()

    def wait_until(deadline):
        while not stopping():
            remaining = deadline - perf_counter()
            if remaining <= 0:
                return True
            stop.wait(min(remaining, _STOP_CHECK_INTERVAL))
        return False

    def capture():
        nonlocal pending, finished, failure
        capture_error = None
        try:
            frames = (_desktop_images(source, stopping, wait_until) if kind == "desktop" else
                      _capture_images(kind, source, stopping, wait_until))
            with closing(frames):
                for index, (image, total) in enumerate(frames, 1):
                    try:
                        if stopping():
                            return
                        if preview is not None:
                            view = _raw_preview(image)
                            try:
                                if stopping():
                                    view.close()
                                    return
                                preview(view)
                            except Exception:
                                view.close()
                                raise
                        with ready:
                            previous, pending = pending, (image, index, total)
                            image = None
                            ready.notify()
                        if previous is not None:
                            previous[0].close()
                    finally:
                        if image is not None:
                            image.close()
        except Exception as error:
            capture_error = error
        finally:
            with ready:
                failure = capture_error
                finished = True
                ready.notify()

    producer = Thread(target=capture, name="BoxLens video capture", daemon=True)
    producer.start()
    try:
        while True:
            with ready:
                while pending is None and not finished and not stopping():
                    ready.wait(_STOP_CHECK_INTERVAL)
                if stopping():
                    return
                if pending is None:
                    if failure is not None:
                        raise failure
                    return
                frame, pending = pending, None
            yield frame
    finally:
        stop.set()
        producer.join()
        if pending is not None:
            pending[0].close()


def _raw_preview(image):
    width, height = image.size
    ratio = min(1, _PREVIEW_SIZE[0] / width, _PREVIEW_SIZE[1] / height)
    size = max(1, round(width * ratio)), max(1, round(height * ratio))
    preview = image.resize(size, Image.Resampling.BILINEAR, reducing_gap=2)
    if preview.mode == "RGB":
        return preview
    with preview:
        return preview.convert("RGB")


def _capture_images(kind, source, cancelled, wait_until):
    if kind == "video":
        path = Path(source)
        if not path.is_file():
            raise ValueError("请选择已存在的本地视频文件。")
        locator = str(path.resolve())
    elif kind == "camera":
        if type(source) is not int or source < 0:
            raise ValueError("摄像头编号必须是非负整数。")
        locator = source
    elif kind == "stream":
        locator = validate_stream_url(source)
    else:
        raise ValueError("未知的识别来源。")
    cv2 = _require_cv2()
    name = _CAPTURE_NAMES[kind]
    capture = None
    try:
        try:
            if kind == "stream":
                capture = cv2.VideoCapture(locator, cv2.CAP_FFMPEG, [
                    cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, _STREAM_TIMEOUT_MS,
                    cv2.CAP_PROP_READ_TIMEOUT_MSEC, _STREAM_TIMEOUT_MS,
                ])
            else:
                capture = cv2.VideoCapture(locator)
            opened = capture.isOpened()
        except Exception:
            if cancelled():
                return
            raise RuntimeError(f"无法打开{name}。") from None
        if cancelled():
            return
        if not opened:
            raise RuntimeError(f"无法打开{name}，请检查输入来源。")
        total = 0
        if kind == "video":
            count = capture.get(cv2.CAP_PROP_FRAME_COUNT)
            total = int(count) if isfinite(count) and count > 0 else 0
            fps = capture.get(cv2.CAP_PROP_FPS)
            frame_period = 1 / fps if isfinite(fps) and fps > 0 else 1 / 30
            media_time = 0.0
        frames = 0
        while not cancelled():
            try:
                ok, frame = capture.read()
            except Exception:
                if cancelled():
                    return
                raise RuntimeError(f"读取{name}画面失败。") from None
            if cancelled():
                return
            if not ok:
                if kind == "video" and frames:
                    return
                if kind == "stream" and frames:
                    raise RuntimeError("视频流已结束或连接中断。")
                raise RuntimeError(f"无法从{name}读取画面。")
            if kind == "video":
                timestamp = capture.get(cv2.CAP_PROP_POS_MSEC) / 1000
                if not frames:
                    started = perf_counter()
                    first_timestamp = timestamp if isfinite(timestamp) and timestamp >= 0 else 0.0
                else:
                    position = timestamp - first_timestamp
                    media_time = position if isfinite(position) and position > media_time else media_time + frame_period
                    if not wait_until(started + media_time):
                        return
            frames += 1
            yield Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)), total
    finally:
        if capture is not None:
            capture.release()


def _desktop_images(source, cancelled, wait_until):
    if source not in (1, None):
        raise ValueError("桌面识别使用主显示器。")
    while not cancelled():
        next_frame = perf_counter() + 1 / 20
        try:
            image = ImageGrab.grab()
        except OSError as error:
            raise RuntimeError(f"无法抓取桌面画面：{error}") from error
        yield image, 0
        if not wait_until(next_frame):
            return
