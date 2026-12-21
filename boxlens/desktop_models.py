"""Model workflows exposed to the local desktop renderer."""

from __future__ import annotations

import base64
from dataclasses import asdict, fields, replace
from io import BytesIO
from itertools import count
import os
from pathlib import Path
from time import monotonic
from uuid import uuid4

from .data import Cancelled, scan_dataset
from .desktop_dataset import current_dataset, current_state_dir, project_context, refresh_dataset, with_dataset_lock
from .evaluation import EvaluationOptions, evaluate_dataset, verify_comparable
from .evaluation_report import comparison_image, export_evaluation, export_model_comparison
from .inference import map_predictions, predict_dataset, propose_mapping, read_sample_image
from .operations import export_batch, plan_predictions, write_in_place
from .recognition import RecognitionModel, RecognitionOptions
from .state import Project, load_negatives
from .training import (
    TrainingFailure, TrainingOptions, export_onnx, find_training_yaml, list_training_runs, resume_options,
    train_detector,
)


_image_results = {}
_evaluations = ()
_prediction = None
_prediction_plan = None


def _options(cls, values, exclude=()):
    return {field.name: values[field.name] for field in fields(cls)
            if field.name in values and field.name not in exclude}


def _model_path(value, trusted, *, pt_only=False):
    if not value:
        raise ValueError("请选择模型权重。")
    path = Path(value).expanduser().resolve()
    suffixes = {".pt"} if pt_only else {".pt", ".onnx"}
    if path.suffix.lower() not in suffixes or not path.is_file():
        raise ValueError("请选择已存在的模型文件。")
    if path.suffix.lower() == ".pt" and trusted is not True:
        raise ValueError("请先确认 .pt 模型来自可信来源。")
    return path


def _update(emit, interval=.06):
    last = 0.0

    def progress(done, total, message):
        nonlocal last
        now = monotonic()
        if done == 0 or done == total or now - last >= interval:
            last = now
            emit({"done": done, "total": total, "message": message})

    return progress


def _picture(image, *, limit=(960, 640)):
    with image.convert("RGB") as rgb, BytesIO() as buffer:
        rgb.thumbnail(limit)
        rgb.save(buffer, format="JPEG", quality=80)
        return "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")


def _target(parent, name):
    parent = Path(parent).resolve()
    if not parent.is_dir():
        raise ValueError("请选择已存在的输出目录。")
    for number in count(1):
        path = parent / (name if number == 1 else f"{name}-{number}")
        if not os.path.lexists(path):
            return path


def recognize(args, emit, cancelled):
    options = RecognitionOptions(**_options(RecognitionOptions, args.get("options", {})))
    kind = args.get("kind", "images")
    if kind not in {"images", "video", "camera", "desktop", "stream"}:
        raise ValueError("请选择已支持的输入来源。")
    source = args.get("source")
    if kind == "images" and (not isinstance(source, list) or not source):
        raise ValueError("请选择需要识别的图片。")
    if kind == "video" and not source:
        raise ValueError("请选择视频。")
    path = _model_path(args.get("model"), args.get("trusted"), pt_only=True)
    _image_results.clear()
    emit({"message": f"正在加载 {path.name}…"})
    model = RecognitionModel(path)
    emit({"event": "model", "task": model.task, "classes": list(model.names.values()),
          "elapsed": model.load_elapsed_ms, "message": "模型已加载"})

    if kind == "images":
        for index, result in enumerate(model.batch_images(source, options, cancelled), 1):
            if result.thumbnail is None:
                preview = ""
            else:
                with result.thumbnail:
                    preview = _picture(result.thumbnail)
            key = str(result.path)
            _image_results[key] = replace(result, thumbnail=None)
            emit({"event": "image", "done": index, "total": len(source), "message": result.path.name,
                  "item": {"path": key, "preview": preview, "error": result.error, "device": result.device,
                           "elapsed": result.elapsed_ms, "detections": [asdict(item) for item in result.detections]}})
        if cancelled():
            raise Cancelled("图片识别已停止。")
        return {"count": len(_image_results), "failed": sum(bool(item.error) for item in _image_results.values())}

    preview_at = output_at = 0.0
    started = monotonic()

    def show_preview(image):
        nonlocal preview_at
        with image:
            now = monotonic()
            if now - preview_at >= 0.10:
                emit({"event": "raw", "image": _picture(image)})
                preview_at = now

    frames = 0
    for result in model.live_frames(kind, source, options, cancelled, preview=show_preview):
        frames += 1
        with result.image:
            now = monotonic()
            if now - output_at < 0.10 and (not result.total or result.index != result.total):
                continue
            output_at = now
            emit({"event": "frame", "image": _picture(result.image), "done": result.index, "total": result.total,
                  "frames": frames, "fps": frames / max(now - started, .001), "device": result.device,
                  "elapsed": result.elapsed_ms, "detections": len(result.detections)})
    if cancelled():
        raise Cancelled("实时识别已停止。")
    return {"count": frames}


def recognition_image(args, emit, cancelled):
    item = _image_results.get(args.get("path"))
    if item is None:
        raise ValueError("请选择一张已完成识别的图片。")
    with item.open_image() as image:
        return {"image": _picture(image, limit=(1920, 1440))}


def _classes(run):
    return [{"name": name, "tp": item.counts.tp, "fp": item.counts.fp, "fn": item.counts.fn,
             "precision": item.counts.precision, "recall": item.counts.recall,
             "ap50": item.ap50, "ap50_95": item.ap50_95}
            for name, item in zip(run.classes, run.class_metrics, strict=True)]


def evaluate(args, emit, cancelled):
    global _evaluations
    _evaluations = ()
    paths = [_model_path(args.get("model"), args.get("trusted"))]
    if args.get("comparison"):
        other = _model_path(args["comparison"], args.get("trusted"))
        if paths[0] == other:
            raise ValueError("请选择两个不同的模型文件。")
        paths.append(other)

    source = args.get("source")
    if source:
        project = Project(Path(source).resolve())
        state_root = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "BoxLens" / "BoxLens" / "projects"
        state_dir = project.state_dir(state_root)
    else:
        project, state_dir = project_context()
    standalone = bool(args.get("standalone")) and bool(source)
    progress = _update(emit)
    progress(0, 0, "正在读取测试集…")
    dataset = scan_dataset(project.source, **project.scan_options(), negatives=load_negatives(state_dir),
                           only_split=None if standalone else "test", progress=progress, cancelled=cancelled)
    options = _options(EvaluationOptions, args.get("options", {}), exclude={"model"})
    runs = tuple(evaluate_dataset(dataset, EvaluationOptions(model, **options), standalone=standalone,
                                  progress=progress, cancelled=cancelled) for model in paths)
    if len(runs) == 2:
        verify_comparable(*runs)
    _evaluations = runs

    return {"runs": [
        {"model": run.options.model, "tp": run.counts.tp, "fp": run.counts.fp, "fn": run.counts.fn,
         "precision": run.counts.precision, "recall": run.counts.recall, "map50": run.map50,
         "map50_95": run.map50_95, "classes": _classes(run), "skipped": run.skipped,
         "rows": [{"key": item.sample.key, "tp": item.true_positives, "fp": len(item.false_positives),
                   "fn": len(item.false_negatives)} for item in run.images]}
        for run in runs
    ]}


def evaluation_image(args, emit, cancelled):
    index = args.get("run", 0)
    runs = _evaluations
    if type(index) is not int or not 0 <= index < len(runs):
        raise ValueError("请先运行评估。")
    run = runs[index]
    item = next((image for image in run.images if image.sample.key == args.get("key")), None)
    if item is None:
        raise ValueError("此图片未纳入评估。")
    with read_sample_image(item.sample) as original:
        with comparison_image(original, item, run, dark=True) as board:
            return {"image": _picture(board, limit=(1400, 1000))}


def evaluation_export(args, emit, cancelled):
    runs = _evaluations
    if not runs:
        raise ValueError("请先运行评估。")
    destination = _target(args["directory"], "boxlens-test-results")
    progress = _update(emit)
    if len(runs) == 2:
        return export_model_comparison(runs, destination, progress=progress, cancelled=cancelled)
    return export_evaluation(runs[0], destination, progress=progress, cancelled=cancelled)


def training_defaults(args, emit, cancelled):
    try:
        dataset = current_dataset()
    except ValueError:
        dataset = None
    return {"data": find_training_yaml(dataset)}


def train(args, emit, cancelled):
    path = _model_path(args.get("model"), args.get("trusted"), pt_only=True)
    values = _options(TrainingOptions, args.get("options", {}), exclude={"data", "weights", "output", "resume_run"})
    options = TrainingOptions(Path(args["data"]), path, Path(args["output"]), **values)
    return _train(options, emit, cancelled)


def _train(options, emit, cancelled):
    try:
        return train_detector(options, progress=_update(emit, interval=0), cancelled=cancelled)
    except TrainingFailure as error:
        emit({"directory": error.directory})
        raise


def training_history(args, emit, cancelled):
    return list_training_runs(Path(args["output"]))


def training_resume(args, emit, cancelled):
    directory = Path(args["directory"]).resolve()
    output = Path(args["output"]).resolve()
    run = next((item for item in list_training_runs(output) if item.directory.resolve() == directory), None)
    if run is None:
        raise ValueError("无法读取该训练记录。")
    options = resume_options(run)
    _model_path(options.weights, args.get("trusted"), pt_only=True)
    return _train(options, emit, cancelled)


def training_export(args, emit, cancelled):
    path = _model_path(args.get("model"), args.get("trusted"), pt_only=True)
    return export_onnx(path, Path(args["destination"]), image_size=args.get("image_size", 640),
                       progress=_update(emit), cancelled=cancelled)


def ai_predict(args, emit, cancelled):
    global _prediction, _prediction_plan
    _prediction = _prediction_plan = None
    dataset = current_dataset()
    path = _model_path(args.get("model"), args.get("trusted"))
    samples = dataset.samples
    if args.get("scope") == "unlabeled":
        samples = tuple(sample for sample in samples if not sample.boxes and not sample.negative)
    if args.get("keys") is not None:
        keys = set(args["keys"])
        samples = tuple(sample for sample in samples if sample.key in keys)
    if not samples:
        raise ValueError("当前范围没有可预测的图片。")
    options = args.get("options", {})
    predictions = predict_dataset(path, samples, confidence=options.get("confidence", .25),
                                  iou=options.get("iou", .45), image_size=options.get("image_size", 640),
                                  progress=_update(emit), cancelled=cancelled)
    token = str(uuid4())
    _prediction = token, dataset, predictions
    return {"token": token, "classes": predictions.model_classes, "skipped": predictions.skipped,
            "mapping": propose_mapping(predictions.model_classes, dataset.classes),
            "items": [{"key": item.sample.key, "path": item.sample.image_path, "size": item.sample.image_size,
                       "existing": [asdict(box) for box in item.sample.boxes],
                       "boxes": [asdict(box) for box in item.boxes]} for item in predictions.predictions]}


@with_dataset_lock
def ai_preview(args, emit, cancelled):
    global _prediction_plan
    if _prediction is None or args.get("token") != _prediction[0] or current_dataset() is not _prediction[1]:
        raise ValueError("数据集已切换或更新，请重新生成候选框。")
    _, dataset, predictions = _prediction
    ignored = {key: set(values) for key, values in args.get("ignored", {}).items()}
    keys = set(args["keys"]) if args.get("keys") is not None else None
    predictions = replace(predictions, predictions=tuple(
        replace(item, boxes=tuple(box for index, box in enumerate(item.boxes)
                                  if index not in ignored.get(item.sample.key, ())))
        for item in predictions.predictions if keys is None or item.sample.key in keys
    ))
    mapping = {int(key): int(value) for key, value in args.get("mapping", {}).items() if value not in ("", None)}
    changes = map_predictions(predictions, mapping, class_count=len(dataset.classes), append=bool(args.get("append")))
    plan = plan_predictions(dataset, changes, progress=_update(emit), cancelled=cancelled)
    token = str(uuid4())
    _prediction_plan = token, dataset, plan
    return {"token": token, "skipped": plan.skipped,
            "changes": [{"key": item.sample.key, "before": item.before_count, "after": item.after_count}
                        for item in plan.changes]}


@with_dataset_lock
def ai_apply(args, emit, cancelled):
    global _prediction_plan
    if _prediction_plan is None or args.get("token") != _prediction_plan[0] or current_dataset() is not _prediction_plan[1]:
        raise ValueError("数据集已切换或更新，请重新预览写入。")
    _, dataset, plan = _prediction_plan
    if not plan.changes:
        raise ValueError("当前方案没有可写入的候选框。")
    progress = _update(emit)
    if args.get("directory"):
        return {"path": export_batch(dataset, plan, _target(args["directory"], "boxlens-ai-labels"),
                                    progress=progress, cancelled=cancelled)}
    if not args.get("confirmed"):
        raise ValueError("请确认就地写入。")
    result = write_in_place(plan, current_state_dir(), progress=progress, cancelled=cancelled)
    _prediction_plan = None
    project = refresh_dataset({}, emit, lambda: False)
    return {"operation": result, "project": project}


COMMANDS = {
    "model.recognize": recognize,
    "model.recognitionImage": recognition_image,
    "model.evaluate": evaluate,
    "model.evaluationImage": evaluation_image,
    "model.evaluationExport": evaluation_export,
    "model.trainingDefaults": training_defaults,
    "model.train": train,
    "model.trainingHistory": training_history,
    "model.trainingResume": training_resume,
    "model.trainingExport": training_export,
    "model.aiPredict": ai_predict,
    "model.aiPreview": ai_preview,
    "model.aiApply": ai_apply,
}
