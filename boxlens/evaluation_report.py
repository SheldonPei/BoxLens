"""Render and export four-panel test-set comparisons."""

from __future__ import annotations

import csv
import json
import os
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image, ImageDraw, ImageFont

from .data import Cancelled
from .evaluation import AP_CONFIDENCE, EvaluatedImage, EvaluationResult
from .inference import Prediction, read_sample_image


_CLASS_COLORS = ("#f5f5f5", "#1644db", "#38c879", "#f2c447", "#ff73a4", "#9068ce", "#48d3df")


@lru_cache(maxsize=24)
def _font(size, bold=False):
    fonts = Path(os.environ.get("SystemRoot", "C:/Windows")) / "Fonts"
    for path in (fonts / ("msyhbd.ttc" if bold else "msyh.ttc"), fonts / "simsun.ttc",
                 Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc")):
        try:
            return ImageFont.truetype(str(path), size), True
        except OSError:
            continue
    return ImageFont.load_default(size=size), False


def _draw_boxes(draw, bounds, boxes, classes, colors, font, supports_cjk, line_width):
    left, top, width, height = bounds
    for box in boxes:
        x1 = left + round((box.cx - box.width / 2) * (width - 1))
        y1 = top + round((box.cy - box.height / 2) * (height - 1))
        x2 = left + round((box.cx + box.width / 2) * (width - 1))
        y2 = top + round((box.cy + box.height / 2) * (height - 1))
        identity = colors.get(box.class_id, box.class_id)
        box_color = _CLASS_COLORS[identity % len(_CLASS_COLORS)]
        draw.rectangle((x1, y1, x2, y2), outline="#142030", width=line_width + 2)
        draw.rectangle((x1, y1, x2, y2), outline=box_color, width=line_width)

        name = classes[box.class_id] if 0 <= box.class_id < len(classes) else str(box.class_id)
        if not supports_cjk and not name.isascii():
            name = f"class {box.class_id}"
        score = f"{box.score:.2f}" if isinstance(box, Prediction) else "1.0"
        caption = f"{name} {score}"
        max_width = width - 8
        if max_width <= 10 or height <= font.size + 6:
            continue
        if font.getlength(caption) > max_width:
            caption = caption[:max_width // max(1, font.size)] + "…"
        text_width = min(width, round(font.getlength(caption)) + 8)
        text_height = font.size + 6
        text_x = max(left, min(x1, left + width - text_width))
        text_y = max(top, min(y1 - text_height, top + height - text_height))
        draw.rectangle((text_x, text_y, text_x + text_width - 1, text_y + text_height - 1), fill=box_color)
        text_color = "white" if identity % len(_CLASS_COLORS) == 1 else "#101c29"
        draw.text((text_x + 4, text_y + text_height / 2), caption, font=font, fill=text_color, anchor="lm")


def comparison_image(original: Image.Image, item: EvaluatedImage, result: EvaluationResult, *,
                     size=None, dark=False) -> Image.Image:
    """Use the same quadrant order and overlays for the desktop preview and PNG export."""
    if size is None:
        scale = min(940 / max(original.size), max(1, 640 / min(original.size)))
        size = (2 * max(180, round(original.width * scale) + 24),
                2 * max(120, round(original.height * scale) + 24))
    width, height = size
    if width < 120 or height < 100:
        raise ValueError("四宫格预览需要至少 120 × 100 像素。")
    board = Image.new("RGB", size, "#707070" if not dark else "#333333")
    draw = ImageDraw.Draw(board)
    cell_w, cell_h = width // 2, height // 2
    gap = max(3, min(15, cell_h // 46))
    title, _ = _font(max(10, min(31, cell_h // 19, cell_w // 9)))
    caption, caption_cjk = _font(max(9, min(26, cell_h // 27)))
    width_limit = cell_w - 2 * gap
    height_limit = cell_h - 2 * gap
    headings = ("Ground Truth", "True Positives", "False Positives", "False Negatives")
    panels = (
        (item.sample.boxes, result.classes, {}),
        (item.true_positive_predictions, result.model_classes, dict(result.class_mapping)),
        (item.false_positives, result.model_classes, dict(result.class_mapping)),
        (item.false_negatives, result.classes, {}),
    )
    factor = min(width_limit / original.width, height_limit / original.height)
    dimensions = max(1, round(original.width * factor)), max(1, round(original.height * factor))
    with original.resize(dimensions, Image.Resampling.LANCZOS) as picture:
        for index, (boxes, classes, colors) in enumerate(panels):
            x, y = (index % 2) * cell_w, (index // 2) * cell_h
            image_x = x + (cell_w - picture.width) // 2
            image_y = y + (cell_h - picture.height) // 2
            board.paste(picture, (image_x, image_y))
            _draw_boxes(draw, (image_x, image_y, picture.width, picture.height), boxes, classes, colors, caption,
                        caption_cjk, max(1, min(4, cell_h // 180)))
            draw.text((x + 5, y + 5), headings[index], font=title, fill="#f5f5f5", anchor="lt", stroke_width=1,
                      stroke_fill="#555555")
        seam = "#f7f7f7"
        draw.line((cell_w, 0, cell_w, height), fill=seam, width=2)
        draw.line((0, cell_h, width, cell_h), fill=seam, width=2)
    return board


def _csv_text(value):
    if value.lstrip().startswith(("=", "+", "-", "@", "＝", "＋", "－", "＠")) or value.startswith(("\t", "\r", "\n")):
        return "'" + value
    return value


def export_model_comparison(runs, destination: Path, *, progress=None, cancelled=None) -> Path:
    """Publish both model reports together with a side-by-side summary."""
    first, second = runs
    destination = Path(destination).absolute()
    resolved = destination.resolve()
    for run in runs:
        if any(resolved.is_relative_to(directory.resolve()) for directory in (run.root, *run.image_directories)):
            raise ValueError("请将评估报告导出到数据集之外，避免报告图片被当成数据集样本。")
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(f"输出目录已存在：{destination}")
    if not destination.parent.is_dir():
        raise ValueError("请选择一个已存在的上级输出目录。")
    with TemporaryDirectory(prefix=".boxlens-comparison-", dir=destination.parent) as temporary:
        stage = Path(temporary) / "comparison"
        stage.mkdir()
        for name, run in zip(("model-a", "model-b"), (first, second), strict=True):
            def report_progress(done, total, message):
                if progress:
                    progress(done, total, f"{name} · {message}")

            export_evaluation(run, stage / name, progress=report_progress, cancelled=cancelled)
        with (stage / "comparison.csv").open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(("report", "model", "images", "tp", "fp", "fn", "precision", "recall", "map50", "map50_95"))
            for name, run in zip(("model-a", "model-b"), (first, second), strict=True):
                counts = run.counts
                writer.writerow((name, _csv_text(str(run.options.model)), len(run.images), *counts, counts.precision,
                                 counts.recall, run.map50, run.map50_95))
        if cancelled and cancelled():
            raise Cancelled("已取消导出模型对比。")
        if destination.exists() or destination.is_symlink():
            raise FileExistsError(f"输出目录已存在：{destination}")
        stage.rename(destination)
    return destination


def export_evaluation(result: EvaluationResult, destination: Path, *, progress=None, cancelled=None) -> Path:
    """Publish a complete report directory after every comparison is written."""
    destination = Path(destination).absolute()
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(f"输出目录已存在：{destination}")
    if not destination.parent.is_dir():
        raise ValueError("请选择一个已存在的上级输出目录。")
    resolved = destination.resolve()
    if any(resolved.is_relative_to(directory.resolve()) for directory in (result.root, *result.image_directories)):
        raise ValueError("请将评估报告导出到数据集之外，避免报告图片被当成数据集样本。")

    def check_cancelled():
        if cancelled and cancelled():
            raise Cancelled("已取消导出评估报告。")

    check_cancelled()
    total = len(result.images)
    with TemporaryDirectory(prefix=".boxlens-evaluation-", dir=destination.parent) as temporary:
        stage = Path(temporary) / "evaluation"
        (stage / "comparisons").mkdir(parents=True)
        with (stage / "results.csv").open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(("image", "status", "tp", "fp", "fn", "comparison", "reason"))
            for index, item in enumerate(result.images, 1):
                check_cancelled()
                key = item.sample.key
                if progress:
                    progress(index - 1, total, key)
                png = f"comparisons/{index:06d}.png"
                try:
                    with read_sample_image(item.sample) as original, comparison_image(original, item, result) as board:
                        board.save(stage / png, compress_level=3)
                except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as error:
                    raise ValueError(f"无法导出 {key} 的对比图：{error}") from error
                writer.writerow((_csv_text(key), "evaluated", item.true_positives, len(item.false_positives),
                                 len(item.false_negatives), png, ""))
            for key, reason in result.skipped:
                check_cancelled()
                writer.writerow((_csv_text(key), "skipped", "", "", "", "", _csv_text(reason)))

        counts, options = result.counts, result.options
        with (stage / "class_metrics.csv").open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(("class_id", "class", "tp", "fp", "fn", "precision", "recall", "ap50", "ap50_95"))
            for index, metrics in enumerate(result.class_metrics):
                check_cancelled()
                row = metrics.counts
                writer.writerow((index, _csv_text(result.classes[index]), *row, row.precision, row.recall,
                                 metrics.ap50, metrics.ap50_95))
        summary = {
            "dataset": str(result.source), "model": str(options.model),
            "confidence": options.confidence, "match_iou": options.match_iou, "image_size": options.image_size,
            "class_matching": options.class_matching, "missing_as_negative": options.missing_as_negative,
            "dataset_classes": result.classes, "model_classes": result.model_classes,
            "class_mapping": dict(result.class_mapping), "evaluated_images": total, "skipped_images": len(result.skipped),
            "tp": counts.tp, "fp": counts.fp, "fn": counts.fn, "precision": counts.precision, "recall": counts.recall,
            "map50": result.map50, "map50_95": result.map50_95, "ap_min_confidence": AP_CONFIDENCE,
        }
        (stage / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        check_cancelled()
        if destination.exists() or destination.is_symlink():
            raise FileExistsError(f"输出目录已存在：{destination}")
        stage.rename(destination)
    if progress:
        progress(total, total, "导出完成")
    return destination
