from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from time import perf_counter
from types import SimpleNamespace

from PIL import Image
import pytest

from boxlens import recognition


class Values(list):
    def tolist(self):
        return list(self)


class Checkpoint:
    task = "segment"
    names = {0: "工件"}

    def __init__(self):
        self.calls = []

    def predict(self, source, **options):
        self.calls.append((source.mode, source.size, options))
        return [SimpleNamespace(
            boxes=SimpleNamespace(xyxy=Values([[5, 8, 18, 21]]), cls=Values([0]), conf=Values([.85])),
            masks=SimpleNamespace(xy=[[(6, 9), (16, 9), (16, 20), (6, 20)]]),
        )]


@pytest.fixture
def checkpoint(tmp_path, monkeypatch):
    path = tmp_path / "权重.pt"
    path.touch()
    checkpoint = Checkpoint()

    def load(weights):
        assert Path(weights) == path.resolve()
        return checkpoint

    monkeypatch.setattr(recognition, "_load_yolo", load)
    monkeypatch.setattr(recognition, "resolve_recognition_device", lambda requested: "cpu" if requested == "auto" else requested)
    return path, checkpoint


def test_standalone_image_batch_orients_unicode_input_and_keeps_per_file_errors(tmp_path, checkpoint):
    path, backend = checkpoint
    model = recognition.RecognitionModel(path)
    assert model.path == path
    assert model.task == "segment"
    assert model.names == {0: "工件"}

    broken = tmp_path / "损坏.png"
    broken.write_bytes(b"invalid image")
    oriented = tmp_path / "倾斜.jpg"
    exif = Image.Exif()
    exif[274] = 6
    Image.new("L", (40, 24), 128).save(oriented, exif=exif)
    regular = tmp_path / "普通.png"
    Image.new("RGB", (48, 32)).save(regular)

    options = recognition.RecognitionOptions(confidence=.35, iou=.55, image_size=96,
                                             max_detections=17, device="cpu", workers=2)
    results = list(model.batch_images((oriented, broken, regular), options, lambda: False))

    assert [result.path for result in results] == [oriented, broken, regular]
    first, failed, last = results
    assert not first.error and not last.error
    assert failed.error and not failed.detections and failed.thumbnail is None
    assert first.thumbnail is not None
    with first.open_image() as image:
        assert image.mode == "RGB"
        assert image.size == (24, 40)
    detection, = first.detections
    assert (detection.class_id, detection.label, detection.confidence) == (0, "工件", .85)
    assert detection.bounds == (5, 8, 18, 21)
    assert detection.polygon == ((6, 9), (16, 9), (16, 20), (6, 20))
    assert [(mode, size) for mode, size, _ in backend.calls] == [("RGB", (24, 40)), ("RGB", (48, 32))]
    predict_options = backend.calls[0][2]
    assert [predict_options[key] for key in ("conf", "iou", "imgsz", "max_det", "device", "save")] == [
        .35, .55, 96, 17, "cpu", False,
    ]


def test_explicit_detection_hides_masks_and_segmentation_requires_a_segment_checkpoint(tmp_path, checkpoint):
    path, backend = checkpoint
    image_path = tmp_path / "image.png"
    Image.new("RGB", (32, 32)).save(image_path)
    stop = lambda: False

    model = recognition.RecognitionModel(path)
    detected, = model.batch_images([image_path], recognition.RecognitionOptions(mode="detect"), stop)
    segmented, = model.batch_images([image_path], recognition.RecognitionOptions(mode="segment"), stop)
    assert detected.detections[0].polygon is None
    assert segmented.detections[0].polygon is not None

    backend.task = "detect"
    model = recognition.RecognitionModel(path)
    with pytest.raises(ValueError):
        list(model.batch_images([image_path], recognition.RecognitionOptions(mode="segment"), stop))
    assert len(backend.calls) == 2


def test_image_batch_cancellation_does_not_start_another_inference(tmp_path, checkpoint):
    path, backend = checkpoint
    images = [tmp_path / f"{index}.png" for index in range(3)]
    for image in images:
        Image.new("RGB", (32, 32)).save(image)
    stopped = Event()
    model = recognition.RecognitionModel(path)
    options = recognition.RecognitionOptions(workers=1)

    results = model.batch_images(images, options, stopped.is_set)
    assert next(results).path == images[0]
    stopped.set()
    assert list(results) == []
    assert len(backend.calls) == 1


@pytest.mark.parametrize("url", ["rtsp://camera.example/live", "http://camera.example/live", "https://camera.example/live"])
def test_stream_url_preserves_valid_network_input(url):
    assert recognition.validate_stream_url(f"  {url}  ") == url


@pytest.mark.parametrize("url", ["", "file:///video.mp4", "camera.example/live", "rtsp:///missing-host"])
def test_stream_url_rejects_missing_hosts_and_non_network_sources(url):
    with pytest.raises(ValueError):
        recognition.validate_stream_url(url)


def test_live_stream_releases_capture_on_stop_and_inference_error(checkpoint, monkeypatch):
    cv2 = pytest.importorskip("cv2")
    np = pytest.importorskip("numpy")
    path, backend = checkpoint
    stopped = Event()
    captures = []
    url = "rtsp://camera.example/live"

    class Capture:
        def __init__(self, source, *args):
            assert source == url
            self.read_count = 0
            self.released = False
            captures.append(self)

        def isOpened(self):
            return True

        def read(self):
            self.read_count += 1
            frame = np.full((32, 24, 3), (11, 22, 33), dtype=np.uint8)
            return True, frame

        def release(self):
            self.released = True

    monkeypatch.setattr(cv2, "VideoCapture", Capture)
    model = recognition.RecognitionModel(path)
    options = recognition.RecognitionOptions(mode="detect", device="cpu")
    frames = model.live_frames("stream", url, options, stopped.is_set)
    frame = next(frames)
    assert frame.image.size == (24, 32)
    assert frame.image.getpixel((0, 31)) == (33, 22, 11)
    assert len(frame.detections) == 1 and frame.elapsed_ms >= 0
    stopped.set()
    assert list(frames) == []
    assert captures[0].read_count >= 1 and captures[0].released

    frames = model.live_frames("stream", url, options, lambda: False)
    assert next(frames).image.size == (24, 32)
    frames.close()
    assert captures[1].released

    def failed_inference(*args, **kwargs):
        raise RuntimeError("inference failed")

    monkeypatch.setattr(backend, "predict", failed_inference)
    with pytest.raises(RuntimeError, match="inference failed"):
        next(model.live_frames("stream", url, options, lambda: False))
    assert captures[2].read_count >= 1 and captures[2].released


@pytest.mark.parametrize(("kind", "timestamps", "fps"), [
    ("video", (3100, 3180, 3260, 3340), 100),
    ("video", (0, 0, 0, 0), 12.5),
    ("stream", (), 0),
])
def test_live_preview_advances_during_slow_inference_and_predicts_the_newest_frame(
    kind, timestamps, fps, checkpoint, monkeypatch, tmp_path,
):
    cv2 = pytest.importorskip("cv2")
    np = pytest.importorskip("numpy")
    path, backend = checkpoint
    video = tmp_path / "fixture.mp4"
    video.touch()
    source = video if kind == "video" else "rtsp://camera.example/live"
    inference_started = Event()
    allow_inference = Event()
    input_advanced = Event()
    stopped = Event()
    released = Event()
    previews = []
    original_predict = backend.predict

    class Capture:
        def __init__(self, location, *args):
            assert location == str(source)
            self.index = 0

        def isOpened(self):
            return True

        def get(self, key):
            if key == cv2.CAP_PROP_FRAME_COUNT:
                return 4
            if key == cv2.CAP_PROP_FPS:
                return fps
            assert key == cv2.CAP_PROP_POS_MSEC
            return timestamps[self.index - 1]

        def read(self):
            if self.index == 1:
                assert inference_started.wait(5)
            if self.index == 4:
                input_advanced.set()
                return False, None
            self.index += 1
            return True, np.full((32, 24, 3), (11, 22, 33 + self.index), dtype=np.uint8)

        def release(self):
            released.set()

    def predict(source, **options):
        if not inference_started.is_set():
            assert previews[0][0] == 34
            inference_started.set()
            assert allow_inference.wait(5)
        return original_predict(source, **options)

    def show(image):
        with image:
            assert image.mode == "RGB"
            previews.append((image.getpixel((0, 31))[0], perf_counter()))

    monkeypatch.setattr(cv2, "VideoCapture", Capture)
    monkeypatch.setattr(backend, "predict", predict)
    model = recognition.RecognitionModel(path)
    frames = model.live_frames(kind, source, recognition.RecognitionOptions(), stopped.is_set, preview=show)
    try:
        with ThreadPoolExecutor(max_workers=1) as executor:
            first = executor.submit(next, frames)
            try:
                if not input_advanced.wait(5) and first.done():
                    first.result()
                assert input_advanced.is_set()
                assert not first.done()
                assert [pixel for pixel, _ in previews] == [34, 35, 36, 37]
                if kind == "video":
                    assert previews[-1][1] - previews[0][1] >= .22
            finally:
                allow_inference.set()
            assert first.result(timeout=5).index == 1
        latest = next(frames)
        assert latest.index == 4
        assert latest.image.getpixel((0, 31)) == (37, 22, 11)
        assert latest.total == (4 if kind == "video" else 0)
        if kind == "stream":
            with pytest.raises(RuntimeError, match="视频流已结束或连接中断"):
                next(frames)
        else:
            assert list(frames) == []
        assert released.is_set() and len(backend.calls) == 2
    finally:
        stopped.set()
        frames.close()


def test_desktop_grabs_only_while_the_task_is_active(checkpoint, monkeypatch):
    path, backend = checkpoint
    stopped = Event()
    grab_calls = []

    def grab():
        grab_calls.append(True)
        return Image.new("RGB", (40, 32), (99, 110, 120))

    monkeypatch.setattr(recognition.ImageGrab, "grab", grab)
    model = recognition.RecognitionModel(path)
    options = recognition.RecognitionOptions()
    frames = model.live_frames("desktop", 1, options, stopped.is_set)
    assert next(frames).image.size == (40, 32)
    stopped.set()
    assert list(frames) == []
    assert grab_calls and len(backend.calls) == 1
