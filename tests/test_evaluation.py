import csv
from dataclasses import replace
import json
from pathlib import Path

from PIL import Image, ImageChops
import pytest

from boxlens import evaluation
from boxlens.data import Cancelled, scan_dataset
from boxlens.evaluation_report import comparison_image, export_evaluation, export_model_comparison
from boxlens.inference import ImagePrediction, Prediction, PredictionSet
from boxlens.split import Assignment, export_dataset


def write_sample(root, split, name, labels):
    image = root / "images" / split / f"{name}.png"
    image.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (120, 80), "#e4e8eb").save(image)
    if labels is not None:
        path = root / "labels" / split / f"{name}.txt"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(labels, encoding="utf-8")


@pytest.fixture
def result(tmp_path, monkeypatch):
    root = tmp_path / "dataset"
    write_sample(root, "train", "unrelated", "0 .26 .5 .25 .4\n")
    write_sample(root, "test", "detail", "0 .26 .5 .25 .4\n1 .72 .5 .25 .4\n")
    write_sample(root, "test", "negative", "")
    write_sample(root, "test", "missing", None)
    write_sample(root, "test", "invalid", "0 1.3 .5 .2 .4\n")
    config = root / "data.yaml"
    config.write_text("train: images/train\ntest: images/test\nnames: [part, defect]\n", encoding="utf-8")
    dataset = scan_dataset(config)
    correct = Prediction(1, .90, .26, .5, .25, .4)
    duplicate = Prediction(1, .65, .26, .5, .25, .4)
    wrong_class = Prediction(1, .80, .72, .5, .25, .4)
    too_far = Prediction(0, .75, .58, .5, .25, .4)
    unexpected_class = Prediction(2, .70, .90, .2, .10, .12)

    def fake_inference(model, samples, **options):
        assert model.name == "checkpoint.pt"
        assert {sample.key for sample in samples} == {"test/detail.png", "test/negative.png"}
        assert options["confidence"] == .001
        return PredictionSet(("defect", "part", "extra"), tuple(
            ImagePrediction(sample, (duplicate, wrong_class, correct, too_far, unexpected_class)
                            if sample.key.endswith("detail.png") else (correct,)) for sample in samples
        ))

    monkeypatch.setattr(evaluation, "predict_dataset", fake_inference)
    return evaluation.evaluate_dataset(dataset, evaluation.EvaluationOptions(tmp_path / "checkpoint.pt"))


def test_evaluation_counts_duplicates_wrong_classes_and_low_overlap(result):
    item, negative = result.images
    assert item.sample.key == "test/detail.png"
    assert item.true_positives == 1
    assert len(item.true_positive_predictions) == 1
    assert item.true_positive_predictions[0].score == .9
    assert len(item.sample.boxes) == 2
    assert sorted(box.score for box in item.false_positives) == [.65, .70, .75, .80]
    assert [box.class_id for box in item.false_negatives] == [1]
    assert len(negative.false_positives) == 1 and not negative.false_negatives
    assert set(dict(result.skipped)) == {"test/invalid.png", "test/missing.png"}
    assert result.counts == (1, 5, 1)


def test_model_comparison_exports_both_runs_and_rejects_mismatched_samples(result, tmp_path):
    second = replace(result, options=replace(result.options, model=Path("second.pt")))
    evaluation.verify_comparable(result, second)
    with pytest.raises(ValueError, match="相同"):
        evaluation.verify_comparable(result, replace(second, images=second.images[:1]))
    report = export_model_comparison((result, second), tmp_path / "comparison")
    with (report / "comparison.csv").open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert [row["report"] for row in rows] == ["model-a", "model-b"]
    assert (report / "model-a/class_metrics.csv").is_file()
    assert (report / "model-b/class_metrics.csv").is_file()


def test_average_precision_includes_predictions_below_review_threshold(tmp_path, monkeypatch):
    (tmp_path / "classes.txt").write_text("part\nunused\n", encoding="utf-8")
    write_sample(tmp_path, "", "part", "0 .5 .5 .2 .2\n")
    dataset = scan_dataset(tmp_path)
    guess = Prediction(0, .1, .5, .5, .2, .2)
    monkeypatch.setattr(evaluation, "predict_dataset", lambda model, samples, **options:
                        PredictionSet(("part",), tuple(ImagePrediction(sample, (guess,)) for sample in samples)))
    scored = evaluation.evaluate_dataset(dataset, evaluation.EvaluationOptions(tmp_path / "local.pt"), standalone=True)

    assert scored.counts == (0, 0, 1)
    assert scored.map50 == pytest.approx(1)
    assert scored.map50_95 == pytest.approx(1)
    assert scored.class_metrics[0].counts == (0, 0, 1)
    assert scored.class_metrics[1].ap50 is None


def test_scanning_only_test_accepts_an_unavailable_training_path(tmp_path):
    write_sample(tmp_path, "test", "part", "0 .5 .5 .4 .3\n")
    config = tmp_path / "data.yaml"
    config.write_text("train: unavailable\ntest: images/test\nnames: [part]\n", encoding="utf-8")
    data = scan_dataset(config, only_split="test")
    assert [(sample.key, sample.split) for sample in data.samples] == [("test/part.png", "test")]


def test_scanning_only_test_keeps_reviewed_negatives_and_flags_overlap(tmp_path):
    root = tmp_path / "project"
    write_sample(root, "test", "shared", "0 .5 .5 .2 .2\n")
    write_sample(root, "test", "empty", None)
    write_sample(tmp_path / "external", "train", "part", "0 .5 .5 .2 .2\n")
    config = root / "data.yaml"
    config.write_text("train: ../external/images/train\nvalidation: images/test/shared.png\n"
                      "test: images/test\nnames: [part]\n", encoding="utf-8")
    full = scan_dataset(config)
    reviewed = next(sample for sample in full.samples if sample.image_path.name == "empty.png")
    subset = scan_dataset(config, only_split="test", negatives={reviewed.key: reviewed.image_signature})
    empty, shared = subset.samples
    assert empty.negative and empty.key == reviewed.key
    assert shared.split == "test" and "split_conflict" in {issue.code for issue in shared.issues}


def test_nc_only_yaml_can_be_used_with_a_model_from_training(tmp_path):
    write_sample(tmp_path, "test", "part", "0 .5 .5 .2 .2\n")
    config = tmp_path / "data.yaml"
    config.write_text("test: images/test\nnc: 1\n", encoding="utf-8")
    assert scan_dataset(config, only_split="test").classes == ("class_0",)


def test_uses_an_exact_overlap_at_maximum_iou_and_accepts_explicit_negatives(tmp_path, monkeypatch):
    (tmp_path / "classes.txt").write_text("part\n", encoding="utf-8")
    write_sample(tmp_path, "", "labeled", "0 .5 .5 .2 .2\n")
    write_sample(tmp_path, "", "missing", None)
    dataset = scan_dataset(tmp_path)
    guess = Prediction(0, .95, .5, .5, .2, .2)
    monkeypatch.setattr(evaluation, "predict_dataset", lambda _model, items, **_options:
                        PredictionSet(("part",), tuple(ImagePrediction(item, (guess,)) for item in items)))
    options = evaluation.EvaluationOptions(tmp_path / "local.onnx", match_iou=1, missing_as_negative=True)
    evaluated = evaluation.evaluate_dataset(dataset, options, standalone=True)
    assert evaluated.counts == (1, 1, 0)
    assert not evaluated.skipped


def test_uses_negative_confirmation_from_a_boxlens_split_export(tmp_path, monkeypatch):
    root = tmp_path / "source"
    write_sample(root, "test", "negative", None)
    (root / "classes.txt").write_text("part\n", encoding="utf-8")
    dataset = scan_dataset(root)
    sample, = dataset.samples
    dataset = scan_dataset(root, negatives={sample.key: sample.image_signature})
    splits = export_dataset(dataset, (Assignment(dataset.samples[0], "test", ""),), tmp_path / "split")
    tested = scan_dataset(splits / "data.yaml", only_split="test")
    guess = Prediction(0, .90, .5, .5, .25, .25)
    monkeypatch.setattr(evaluation, "predict_dataset", lambda _model, items, **_options:
                        PredictionSet(("part",), tuple(ImagePrediction(item, (guess,)) for item in items)))

    scored = evaluation.evaluate_dataset(tested, evaluation.EvaluationOptions(tmp_path / "local.pt"))

    assert scored.counts == (0, 1, 0)
    assert not scored.skipped


def test_export_outputs_the_four_panels_and_per_image_counts(result, tmp_path):
    target = export_evaluation(result, tmp_path / "report")
    with (target / "results.csv").open(encoding="utf-8-sig", newline="") as stream:
        rows = {row["image"]: row for row in csv.DictReader(stream)}
    scored = rows["test/detail.png"]
    assert (scored["tp"], scored["fp"], scored["fn"]) == ("1", "4", "1")
    assert rows["test/missing.png"]["status"] == "skipped"
    assert rows["test/missing.png"]["reason"]
    with Image.open(target / Path(scored["comparison"])) as picture:
        half_width, half_height = picture.width // 2, picture.height // 2
        assert picture.width >= 1280
        # Ignore headers and margins. Ground truth and the three outcome panels have distinct boxes.
        crop = (45, 65, half_width - 45, half_height - 35)
        original = picture.crop(crop)
        for x, y in ((half_width, 0), (0, half_height), (half_width, half_height)):
            other = picture.crop((crop[0] + x, crop[1] + y, crop[2] + x, crop[3] + y))
            assert ImageChops.difference(original, other).getbbox() is not None
    summary = json.loads((target / "summary.json").read_text(encoding="utf-8"))
    assert summary["precision"] == pytest.approx(1 / 6)
    assert summary["recall"] == .5


def test_true_positive_panel_omits_unmatched_predictions(result):
    item = result.images[0]
    with Image.new("RGB", (120, 80), "#e4e8eb") as image, comparison_image(image, item, result,
                                                                           size=(800, 560)) as board:
        # The isolated prediction at x=.90 is visible in FP and absent from TP.
        tp = board.crop((720, 32, 782, 85))
        fp = board.crop((320, 312, 382, 365))
        assert tp.getcolors() == [(62 * 53, (228, 232, 235))]
        assert len(fp.getcolors()) > 1


def test_preview_can_render_a_thin_image(result):
    with Image.new("RGB", (2400, 1), "white") as image, comparison_image(image, result.images[0], result,
                                                                          size=(520, 360)) as board:
        assert board.size == (520, 360)


def test_export_protects_spreadsheet_cells_that_begin_with_formulas(result, tmp_path):
    report = export_evaluation(replace(result, skipped=(("=formula.png", "=formula reason"),)), tmp_path / "report")
    with (report / "results.csv").open(encoding="utf-8-sig", newline="") as stream:
        row = list(csv.DictReader(stream))[-1]
    assert row["image"] == "'=formula.png"
    assert row["reason"] == "'=formula reason"


def test_export_rejects_directories_indexed_as_external_test_images(result, tmp_path):
    dataset = tmp_path / "external"
    write_sample(dataset, "test", "part", "0 .5 .5 .2 .2\n")
    config = result.root / "external.yaml"
    config.write_text("test: ../external/images/test\nnames: [part]\n", encoding="utf-8")
    data = scan_dataset(config, only_split="test")
    outside = dataset / "images/test/report"
    with pytest.raises(ValueError, match="数据集之外"):
        export_evaluation(replace(result, image_directories=data.image_directories), outside)
    assert not outside.exists()


def test_cancelled_export_does_not_leave_partial_outputs(result, tmp_path):
    target = tmp_path / "report"
    cancel = False

    def progress(current, total, message):
        nonlocal cancel
        cancel = current == 1

    with pytest.raises(Cancelled):
        export_evaluation(result, target, progress=progress, cancelled=lambda: cancel)
    assert not target.exists()
    assert not tuple(tmp_path.glob(".boxlens-evaluation-*"))
