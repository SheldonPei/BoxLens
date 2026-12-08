from dataclasses import replace
from pathlib import Path
import sys
from types import SimpleNamespace

from PIL import Image
import pytest

from boxlens import inference
from boxlens.data import Box, Cancelled, Issue, scan_dataset


def sample_in(directory: Path):
    image_path = directory / "images" / "件.jpg"
    image_path.parent.mkdir(parents=True)
    exif = Image.Exif()
    exif[274] = 6
    Image.new("L", (20, 10), 128).save(image_path, exif=exif)
    (directory / "classes.txt").write_text("工件\n缺口\n", encoding="utf-8")
    return scan_dataset(directory).samples[0]


def test_match_only_unique_class_names_on_both_sides():
    assert inference.propose_mapping(
        (" 工件 ", "DEFECT", "bolt", "BOLT", "Nut", "missing", ""),
        ("defect", "nut", "工件", " bolt", "NUT ", ""),
    ) == {0: 2, 1: 0}


def test_mapping_protects_manual_labels_and_uses_best_candidate(tmp_path):
    sample = sample_in(tmp_path)
    manual = Box(1, .5, .5, .25, .25)
    labelled = replace(sample, label_state="valid", boxes=(manual,))
    proposals = (
        inference.Prediction(0, .8, .51, .5, .25, .25),
        inference.Prediction(0, .6, .21, .2, .2, .2),
        inference.Prediction(0, .9, .2, .2, .2, .2),
        inference.Prediction(1, .9, .8, .8, .2, .2),
        inference.Prediction(0, .9, .1, .1, .8, .8),
    )
    result = inference.PredictionSet(("缺口", "other"), (inference.ImagePrediction(labelled, proposals),))
    assert inference.map_predictions(result, {0: 1}, class_count=2) == {}
    assert inference.map_predictions(result, {0: 1, 1: 9}, class_count=2, append=True) == {
        sample.key: (manual, Box(1, .2, .2, .2, .2)),
    }
    for protected in (
        replace(sample, negative=True),
        replace(sample, label_state="invalid"),
        replace(sample, issues=(Issue("pair_collision", str(sample.label_path), "冲突"),)),
    ):
        result = replace(result, predictions=(inference.ImagePrediction(protected, proposals),))
        assert inference.map_predictions(result, {0: 1}, class_count=2, append=True) == {}
    assert not sample.label_path.exists()


class Values(list):
    def tolist(self):
        return list(self)


def test_local_inference_uses_oriented_rgb_and_skips_changed_images(tmp_path, monkeypatch):
    sample = sample_in(tmp_path)
    stale = replace(sample, key="old", image_signature="old")
    path = tmp_path / "trained.pt"
    path.touch()
    boxes = SimpleNamespace(
        xyxyn=Values([[0, .25, 1, .75], [.5, .5, .5, .8], [0, 0, 1, 1]]),
        cls=Values([1, 0, 7]), conf=Values([.95, .99, .99]),
    )

    class Detector:
        task = "detect"
        predictor = SimpleNamespace(model=SimpleNamespace(task=None))
        def __init__(self, model, **options):
            assert Path(model) == path.resolve()
        def predict(self, source, **options):
            assert source.size == (10, 20)
            assert source.mode == "RGB"
            assert (options["conf"], options["iou"], options["imgsz"], options["device"]) == (.35, .65, 96, "cpu")
            return [SimpleNamespace(names={1: "缺口", 0: "工件"}, boxes=boxes)]

    monkeypatch.setitem(sys.modules, "ultralytics", SimpleNamespace(YOLO=Detector))
    progress = []
    result = inference.predict_dataset(path, (stale, sample), confidence=.35, iou=.65, image_size=96,
                                       progress=lambda done, total, msg: progress.append((done, total)))
    assert result.model_classes == ("工件", "缺口")
    assert result.predictions == (inference.ImagePrediction(
        sample, (inference.Prediction(1, .95, .5, .5, 1, .5),)
    ),)
    assert [key for key, _ in result.skipped] == ["old"]
    assert progress[-1] == (2, 2)
    assert not sample.label_path.exists()


def test_missing_local_weights_and_cancellation(tmp_path):
    sample = sample_in(tmp_path)
    path = tmp_path / "yolov8n.pt"
    with pytest.raises((FileNotFoundError, ValueError), match=r"yolov8n\.pt"):
        inference.predict_dataset(path, (sample,))
    path.touch()
    with pytest.raises(Cancelled):
        inference.predict_dataset(path, (sample,), cancelled=lambda: True)


@pytest.mark.parametrize("name", ["https://example.invalid/model.pt", "//example.invalid/share/model.onnx"])
def test_remote_model_location_is_rejected_before_resolution(name, monkeypatch):
    def unexpected_resolve(*args, **kwargs):
        pytest.fail("A remote model location reached filesystem resolution")

    monkeypatch.setattr(Path, "resolve", unexpected_resolve)
    with pytest.raises(ValueError, match="本地"):
        inference.predict_dataset(Path(name), ())


def test_real_onnx_detection_on_cpu(tmp_path, monkeypatch):
    monkeypatch.setenv("YOLO_OFFLINE", "true")
    monkeypatch.setenv("YOLO_AUTOINSTALL", "false")
    onnx = pytest.importorskip("onnx")
    np = pytest.importorskip("numpy")
    pytest.importorskip("onnxruntime")
    pytest.importorskip("ultralytics")
    sample = sample_in(tmp_path)
    # A compact YOLO-style head on a 64x64 input produces a full-height,
    # half-width box centered on the letterboxed portrait image.
    predictions = np.zeros((1, 5, 84), dtype=np.float32)
    predictions[0, :, 0] = [32, 32, 16, 64, .9]
    h = onnx.helper
    constant = h.make_node("Constant", [], ["output0"], value=onnx.numpy_helper.from_array(predictions))
    graph = h.make_graph([constant], "local_detector",
                         [h.make_tensor_value_info("images", onnx.TensorProto.FLOAT, [1, 3, 64, 64])],
                         [h.make_tensor_value_info("output0", onnx.TensorProto.FLOAT, [1, 5, 84])])
    model = h.make_model(graph, opset_imports=[h.make_opsetid("", 13)], ir_version=8)
    h.set_model_props(model, {"task": "detect", "stride": "32", "names": "{0: 'part'}", "imgsz": "[64, 64]",
                              "batch": "1", "channels": "3", "args": "{'nms': False}", "end2end": "False"})
    path = tmp_path / "fixture.onnx"
    onnx.save(model, path)
    result = inference.predict_dataset(path, (sample,), image_size=64)
    assert result.model_classes == ("part",)
    box, = result.predictions[0].boxes
    assert (box.class_id, box.score, box.cx, box.cy, box.width, box.height) == pytest.approx((0, .9, .5, .5, .5, 1))


def test_real_locally_generated_pt_checkpoint(tmp_path, monkeypatch):
    monkeypatch.setenv("YOLO_OFFLINE", "true")
    monkeypatch.setenv("YOLO_AUTOINSTALL", "false")
    ultralytics = pytest.importorskip("ultralytics")
    sample = sample_in(tmp_path)
    path = tmp_path / "checkpoint.pt"
    ultralytics.YOLO("yolov8n.yaml").save(str(path))
    result = inference.predict_dataset(path, (sample,), confidence=.99, image_size=64)
    assert len(result.model_classes) == 80
    assert result.predictions == (inference.ImagePrediction(sample, ()),)
