"""Run a local test set and inspect detection errors side by side."""

from __future__ import annotations

from dataclasses import dataclass, replace
from functools import partial
from itertools import count
from pathlib import Path
import tkinter as tk
from tkinter import filedialog

import customtkinter as ctk
from PIL import Image, ImageTk

from ..data import Sample, file_digest, scan_dataset
from ..evaluation import EvaluationOptions, EvaluationResult, evaluate_dataset, verify_comparable
from ..evaluation_report import comparison_image, export_evaluation, export_model_comparison
from ..inference import read_sample_image
from ..state import Project, load_negatives
from .common import (
    FONT, NumberEntry, Page, Table, button, card, check, color, combo, dialog, entry, frame, label, open_local_path,
)


_MATCHING = {"按名称": "name", "按编号": "id"}
_FILTERS = ("全部图片", "有误检", "有漏检", "已跳过")


@dataclass(frozen=True)
class EvaluationSession:
    runs: tuple[EvaluationResult, ...]
    samples: tuple[Sample, ...]


class _ComparisonPreview(tk.Canvas):
    def __init__(self, parent):
        super().__init__(parent, background=color("base"), highlightthickness=0, width=1, height=1)
        self.item = self.result = self._image = self._photo = self._redraw_id = None
        self.message = "运行测试后可逐张查看四宫格。"
        self.bind("<Configure>", self.redraw)

    def show(self, item, result, message=""):
        if item is self.item and result is self.result and message == self.message:
            return
        if self._image is not None:
            self._image.close()
            self._image = None
        self.item, self.result, self.message = item, result, message
        if item is not None:
            try:
                with read_sample_image(item.sample) as original:
                    original.thumbnail((1440, 960), Image.Resampling.LANCZOS)
                    self._image = original.copy()
            except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as error:
                self.message = f"无法预览图片。{error}"
        self.redraw()

    def redraw(self, _event=None):
        if self._redraw_id is None:
            self._redraw_id = self.after_idle(self._draw)

    def _draw(self):
        self._redraw_id = None
        self.delete("all")
        self._photo = None
        width, height = self.winfo_width(), self.winfo_height()
        if self._image is None:
            self.create_text(width / 2, height / 2, text=self.message, fill=color("muted"), font=(FONT, 10),
                             width=max(30, width - 36), justify="center")
        elif width >= 120 and height >= 100:
            with comparison_image(self._image, self.item, self.result, size=(width, height),
                                  dark=ctk.get_appearance_mode() == "Dark") as board:
                self._photo = ImageTk.PhotoImage(board, master=self)
            self.create_image(0, 0, image=self._photo, anchor="nw", tags="comparison")

    def destroy(self):
        if self._redraw_id is not None:
            self.after_cancel(self._redraw_id)
        if self._image is not None:
            self._image.close()
        super().destroy()


class EvaluationPage(Page):
    def __init__(self, parent, host):
        super().__init__(parent, "测试集评估")
        self.host = host
        self.dataset = self.result = self.report_path = None
        self._runs = ()
        self._result_project = None
        self._source = None
        self._current_project = None
        self._use_folder = False
        self._images = {}
        self._skipped = {}
        self._review_samples = {}
        self.source_value = tk.StringVar(self, value="未选择测试数据")
        self.model_value = tk.StringVar(self)
        self.comparison_model = tk.StringVar(self)

        self.run_button = button(self.header, "运行测试", self.run, kind="primary", width=99, state="disabled")
        self.run_button.pack(side="right")
        self.export_button = button(self.header, "导出结果…", self.export, width=100, state="disabled")
        self.export_button.pack(side="right", padx=(0, 8))
        self.settings_button = button(self.header, "隐藏配置", self._toggle_settings, kind="flat", width=78)
        self.settings_button.pack(side="right", padx=(0, 5))
        self.metrics_button = button(self.header, "类别指标…", self._show_metrics, state="disabled", width=88)
        self.metrics_button.pack(side="right", padx=(0, 5))

        self.body.grid_columnconfigure(0, weight=1)
        self.body.grid_rowconfigure(2, weight=1)
        self._build_settings()
        self._build_summary()
        self._build_results()

    def _build_settings(self):
        self.settings = card(self.body)
        self.settings.grid(row=0, column=0, sticky="ew", pady=(0, 11))
        self.settings.grid_columnconfigure(1, weight=1)
        label(self.settings, "测试数据", kind="field").grid(row=0, column=0, padx=(13, 9), pady=(10, 6), sticky="w")
        entry(self.settings, textvariable=self.source_value, state="readonly", width=1).grid(
            row=0, column=1, sticky="ew", pady=(10, 6))
        self.source_button = button(self.settings, "选择测试集文件夹…", self._choose_folder, width=139)
        self.source_button.grid(row=0, column=2, padx=(8, 5), pady=(10, 6), sticky="ew")
        self.yaml_button = button(self.settings, "选择 YAML…", self.choose_yaml, width=92)
        self.yaml_button.grid(row=0, column=3, padx=(0, 9), pady=(10, 6), sticky="ew")

        label(self.settings, "检测模型", kind="field").grid(row=1, column=0, padx=(13, 9), pady=(0, 7), sticky="w")
        entry(self.settings, textvariable=self.model_value, state="readonly", width=1).grid(
            row=1, column=1, sticky="ew", pady=(0, 7))
        button(self.settings, "导入 PT / ONNX…", self._choose_model, width=124).grid(
            row=1, column=2, columnspan=2, padx=(8, 9), pady=(0, 7), sticky="ew")

        label(self.settings, "对比模型（可选）", kind="field").grid(row=2, column=0, padx=(13, 9), pady=(0, 7), sticky="w")
        entry(self.settings, textvariable=self.comparison_model, state="readonly", width=1).grid(
            row=2, column=1, sticky="ew", pady=(0, 7))
        button(self.settings, "选择对比模型…", lambda: self._choose_model(comparison=True), width=124).grid(
            row=2, column=2, padx=(8, 5), pady=(0, 7), sticky="ew")
        button(self.settings, "清除", lambda: self.set_comparison_model(None), width=80).grid(
            row=2, column=3, padx=(0, 9), pady=(0, 7), sticky="ew")

        options = frame(self.settings)
        options.grid(row=3, column=0, columnspan=4, sticky="ew", padx=(13, 10), pady=(1, 10))
        self.confidence = NumberEntry(options, .25, minimum=0, maximum=1, step=.05, decimals=2, width=53)
        self.match_iou = NumberEntry(options, .50, minimum=.01, maximum=1, step=.05, decimals=2, width=53)
        self.image_size = NumberEntry(options, 640, minimum=32, maximum=4096, step=32, width=59)
        self.match_by = combo(options, _MATCHING, width=86)
        for title, widget in (("置信度", self.confidence), ("匹配 IoU", self.match_iou), ("输入尺寸", self.image_size),
                              ("类别", self.match_by)):
            label(options, title, kind="field").pack(side="left", padx=(0, 5))
            widget.pack(side="left", padx=(0, 11))
        self.missing_as_negative = tk.BooleanVar(self, value=False)
        check(options, "缺失标签计为负样本", variable=self.missing_as_negative).pack(side="right")

    def _build_summary(self):
        self.summary = card(self.body)
        self.figures = []
        captions = ("已评估", "正确检出 TP", "误检 FP", "漏检 FN", "查准率", "召回率", "跳过",
                    "mAP50", "mAP50–95")
        for column, caption in enumerate(captions):
            self.summary.grid_columnconfigure(column, weight=1, uniform="evaluation")
            field = frame(self.summary)
            field.grid(row=0, column=column, sticky="ew", padx=10, pady=(5, 6))
            label(field, caption, kind="caption", anchor="w").pack(fill="x")
            figure = label(field, "—", kind="section", anchor="w")
            figure.pack(fill="x")
            self.figures.append(figure)

    def _build_results(self):
        results = frame(self.body)
        results.grid(row=2, column=0, sticky="nsew")
        results.grid_columnconfigure(1, weight=1)
        results.grid_rowconfigure(0, weight=1)

        listing = card(results, width=257)
        listing.grid(row=0, column=0, sticky="nsew", padx=(0, 11))
        listing.pack_propagate(False)
        toolbar = frame(listing)
        toolbar.pack(fill="x", padx=11, pady=(8, 7))
        label(toolbar, "测试图片", kind="section").pack(side="left")
        self.filter = combo(toolbar, _FILTERS, command=self._show_rows, width=105, state="disabled")
        self.filter.pack(side="right")
        self.context = label(listing, kind="caption", width=1, anchor="w", justify="left", wraplength=230)
        self.context.pack(side="bottom", fill="x", padx=11, pady=(0, 7))
        self.table = Table(listing, ("图片", "误检", "漏检"), (119, 52, 52), empty="暂无测试结果")
        self.table.pack(fill="both", expand=True, padx=9, pady=(0, 7))
        self.table.tree.bind("<<TreeviewSelect>>", self._show_selection)

        stage = card(results)
        stage.grid(row=0, column=1, sticky="nsew")
        preview_header = frame(stage)
        preview_header.pack(fill="x", padx=10, pady=(6, 4))
        self.preview_title = label(preview_header, "四宫格预览", kind="field", anchor="w", width=1)
        self.preview_title.pack(side="left", fill="x", expand=True)
        self.enlarge_button = button(preview_header, "放大预览", self._enlarge, kind="flat", width=73, height=29,
                                     state="disabled")
        self.enlarge_button.pack(side="right")
        self.edit_button = button(preview_header, "去标注", self._edit_sample, kind="flat", width=62, height=29,
                                  state="disabled")
        self.edit_button.pack(side="right")
        self.open_button = button(preview_header, "打开报告目录", self._open_report, kind="flat", width=102, height=29)
        self.run_choice = combo(preview_header, ("模型 A", "模型 B"), command=self._select_run, width=76)
        self.preview = _ComparisonPreview(stage)
        self.preview.pack(fill="both", expand=True, padx=4, pady=(0, 4))

    def _toggle_settings(self):
        self._show_settings(not self.settings.winfo_manager())

    def _show_settings(self, visible):
        if visible:
            self.settings.grid(row=0, column=0, sticky="ew", pady=(0, 11))
            self.settings_button.configure(text="隐藏配置")
        else:
            self.settings.grid_forget()
            self.settings_button.configure(text="显示配置")

    def choose_yaml(self):
        path = filedialog.askopenfilename(parent=self, title="选择包含 test 划分的 YOLO 配置",
                                          filetypes=[("YOLO YAML", "*.yaml *.yml")])
        if path:
            self.set_source(path)

    def _choose_folder(self):
        path = filedialog.askdirectory(parent=self, title="选择含 images、labels 和 classes.txt 的测试集文件夹")
        if path:
            self.set_source(path, use_folder=True)

    def _choose_model(self, *, comparison=False):
        path = filedialog.askopenfilename(parent=self, title="选择用于评估的本地检测模型",
                                          filetypes=[("检测模型", "*.pt *.onnx")])
        if path:
            if comparison:
                self.set_comparison_model(path)
            else:
                self.set_model(path)

    def set_comparison_model(self, path):
        value = str(path) if path else ""
        if value != self.comparison_model.get():
            self._clear_result()
            self.comparison_model.set(value)

    def set_dataset(self, dataset):
        previous = self._current_project
        self._current_project = self.host.project
        self.dataset = dataset
        if self._source is None:
            if previous != self._current_project:
                self._clear_result()
            self.set_source(None)

    def set_source(self, path, *, use_folder=False):
        source = Path(path) if path else None
        if (source, use_folder) != (self._source, self._use_folder):
            self._clear_result()
        self._source = source
        self._use_folder = use_folder
        source = self._source or (self.dataset.source if self.dataset is not None else None)
        self.source_value.set(str(source) if source else "未选择测试数据")
        self._update_run_button()

    def set_model(self, path):
        value = str(path)
        if value != self.model_value.get():
            self._clear_result()
            self.model_value.set(value)
        self._update_run_button()

    def _update_run_button(self):
        ready = (self._source is not None or self.dataset is not None) and bool(self.model_value.get())
        self.run_button.configure(state="normal" if ready else "disabled")

    def _clear_result(self):
        self._show_settings(True)
        if self.result is None:
            return
        self.result = self.report_path = None
        self._runs = ()
        self._result_project = None
        self._images.clear()
        self._skipped.clear()
        self._review_samples.clear()
        self.summary.grid_forget()
        self.open_button.pack_forget()
        self.run_choice.pack_forget()
        self.export_button.configure(state="disabled")
        self.metrics_button.configure(state="disabled", text="类别指标…")
        self.edit_button.configure(state="disabled")
        self.enlarge_button.configure(state="disabled")
        self.filter.set(_FILTERS[0])
        self.filter.configure(state="disabled")
        self.table.set_rows(())
        self.table.set_empty("暂无测试结果")
        self.context.configure(text="")
        self.preview_title.configure(text="四宫格预览")
        self.preview.show(None, None, "运行测试后可逐张查看四宫格。")

    def run(self):
        if self.run_button.cget("state") == "disabled":
            return
        if self.host.busy:
            self.host.notice("另一个任务正在运行。")
            return
        try:
            options = EvaluationOptions(
                Path(self.model_value.get()), confidence=self.confidence.value(), match_iou=self.match_iou.value(),
                image_size=self.image_size.value(), class_matching=_MATCHING[self.match_by.get()],
                missing_as_negative=self.missing_as_negative.get(),
            )
        except ValueError as error:
            self.host.report_error(str(error))
            return
        comparison = self.comparison_model.get()
        models = (options.model, Path(comparison)) if comparison else (options.model,)
        if len(models) == 2 and models[0].resolve() == models[1].resolve():
            self.host.report_error("请选择两个不同的模型文件。")
            return
        for model in models:
            if model.suffix.casefold() == ".pt" and not self.host.confirm_checkpoint(model):
                return
        project = Project(self._source) if self._source is not None else self._current_project
        if project is None:
            return
        standalone = self._use_folder
        states = self.host.state_root / "projects"

        def work(progress, cancelled):
            progress(0, 0, "读取测试集路径")
            dataset = scan_dataset(project.source, **project.scan_options(), negatives=load_negatives(project.state_dir(states)),
                                   only_split=None if standalone else "test", progress=progress, cancelled=cancelled)
            runs = tuple(evaluate_dataset(dataset, replace(options, model=model), standalone=standalone,
                                          progress=progress, cancelled=cancelled) for model in models)
            if len(runs) == 2:
                verify_comparable(*runs)
            return EvaluationSession(runs, dataset.samples)

        def finish(session):
            runs = session.runs
            self._runs = runs
            self._result_project = project
            self._review_samples = {sample.key: sample for sample in session.samples}
            self.report_path = None
            self.open_button.pack_forget()
            if len(runs) == 2:
                self.run_choice.set("模型 A")
                self.run_choice.pack(side="right", padx=(0, 6))
            else:
                self.run_choice.pack_forget()
            self._show_result(runs[0])

        self.host.start_job("运行测试集评估", work, finish, notify=True)

    def _show_result(self, result):
        self.result = result
        self._images = {item.sample.key: item for item in result.images}
        self._skipped = dict(result.skipped)
        counts = result.counts
        stats = (f"{len(self._images):,}", f"{counts.tp:,}", f"{counts.fp:,}", f"{counts.fn:,}",
                 self._percent(counts.precision), self._percent(counts.recall), f"{len(self._skipped):,}",
                 self._percent(result.map50), self._percent(result.map50_95))
        for widget, value in zip(self.figures, stats):
            widget.configure(text=value)
        self.summary.grid(row=1, column=0, sticky="ew", pady=(0, 11))
        self.export_button.configure(state="normal")
        self.metrics_button.configure(state="normal", text="模型对比…" if len(self._runs) == 2 else "类别指标…")
        self.filter.configure(state="readonly")
        self.filter.set(_FILTERS[0])
        options = result.options
        context = f"{result.root.name or result.source.name} · {options.model.name}\n"
        context += f"置信度 {options.confidence:g} · 匹配 IoU {options.match_iou:g}"
        unmapped = len(result.classes) - len({target for _, target in result.class_mapping})
        if result.images and unmapped:
            context += f"\n{unmapped:,} 个标注类别未匹配"
        self.context.configure(text=context)
        self._show_settings(False)
        self._show_rows()
        self.host.notice(f"测试完成 · 已评估 {len(self._images):,} 张 · 跳过 {len(self._skipped):,} 张")

    @staticmethod
    def _percent(value):
        return "—" if value is None else f"{value:.1%}"

    def _select_run(self, choice):
        if len(self._runs) != 2:
            return
        current_filter, selected = self.filter.get(), self.table.selected_keys()
        self._show_result(self._runs[choice == "模型 B"])
        self.filter.set(current_filter)
        self._show_rows()
        if selected:
            self.table.select(selected[0])

    def _show_metrics(self):
        if not self._runs:
            return
        comparing = len(self._runs) == 2
        window = dialog(self, "模型对比" if comparing else "类别指标", "1030x500" if comparing else "780x500")
        window.minsize(680, 350)
        page = Page(window, "同一测试集模型对比" if comparing else "测试集类别指标")
        page.pack(fill="both", expand=True)
        format_percent = self._percent
        prefixes = ("A", "B") if comparing else ("",)
        for prefix, run in zip(prefixes, self._runs, strict=True):
            identity = f"{prefix} · " if prefix else ""
            label(page.body, f"{identity}{run.options.model.name} · mAP50 {format_percent(run.map50)} · "
                  f"mAP50–95 {format_percent(run.map50_95)}", kind="field").pack(anchor="w", pady=(0, 5))
        columns = ("TP / FP / FN", "查准率", "召回率", "AP50", "AP50–95")
        headings = ("类别",) + tuple(f"{prefix} {column}".strip() for prefix in prefixes for column in columns)
        table = Table(page.body, headings, (138,) + (95, 77, 77, 70, 76) * len(prefixes))
        table.pack(fill="both", expand=True)
        rows = []
        for index, name in enumerate(self._runs[0].classes):
            row = [name]
            for run in self._runs:
                metric = run.class_metrics[index]
                row.extend((" / ".join(map(str, metric.counts)), format_percent(metric.counts.precision),
                            format_percent(metric.counts.recall), format_percent(metric.ap50),
                            format_percent(metric.ap50_95)))
            rows.append(row)
        table.set_rows(rows)

    def _show_rows(self, *_):
        selected = self.filter.get()
        available = []
        if selected != _FILTERS[3]:
            for key, item in self._images.items():
                if selected == _FILTERS[1] and not item.false_positives:
                    continue
                if selected == _FILTERS[2] and not item.false_negatives:
                    continue
                available.append((key, len(item.false_positives), len(item.false_negatives)))
        if selected in (_FILTERS[0], _FILTERS[3]):
            available.extend((key, "—", "—") for key in self._skipped)
        self.table.set_rows(available, (key for key, _, _ in available))
        self.table.set_empty("没有符合筛选条件的图片")
        if available:
            self.table.select(available[0][0])
        self._show_selection()

    def _show_selection(self, *_):
        if self.result is None:
            return
        keys = self.table.selected_keys()
        key = keys[0] if keys else ""
        item = self._images.get(key)
        self.preview_title.configure(text=key or "四宫格预览")
        self.enlarge_button.configure(state="normal" if item else "disabled")
        sample = self._review_samples.get(key)
        self.edit_button.configure(state="normal" if sample and sample.image_size else "disabled")
        message = "" if item else self._skipped.get(key, "选择图片查看评估结果。")
        self.preview.show(item, self.result, message)

    def _edit_sample(self):
        keys = self.table.selected_keys()
        sample = self._review_samples.get(keys[0]) if keys else None
        if sample and self._result_project is not None:
            self.host.annotate_evaluation_sample(self._result_project, sample, self.result.classes,
                                                 standalone=self._use_folder)

    def return_from_annotation(self):
        keys = self.table.selected_keys()
        sample = self._review_samples.get(keys[0]) if keys else None
        if sample is None:
            return
        try:
            changed = file_digest(sample.label_path) != sample.label_digest
        except OSError:
            changed = True
        if changed:
            self.host.notice("标签已修改。当前显示上次评估结果，重新运行可更新指标。")

    def _enlarge(self):
        if self.preview.item is None:
            return
        window = dialog(self, self.preview.item.sample.key, "960x704")
        preview = _ComparisonPreview(window)
        preview.pack(fill="both", expand=True, padx=8, pady=8)
        preview.show(self.preview.item, self.result)

    def apply_preferences(self):
        self.preview.configure(background=color("base"))
        self.preview.redraw()

    def export(self):
        if self.result is None or self.host.busy:
            return
        result, runs = self.result, self._runs
        folder = filedialog.askdirectory(parent=self, title="选择评估报告保存位置", initialdir=str(result.root.parent))
        if not folder:
            return
        parent = Path(folder)
        destination = parent / "boxlens-test-results"
        for suffix in count(2):
            if not destination.exists() and not destination.is_symlink():
                break
            destination = parent / f"boxlens-test-results-{suffix}"

        def finish(path):
            self.report_path = path
            self.open_button.pack(side="right", padx=(0, 5))
            self.host.notice(f"评估报告已保存到 {path}")

        export = (partial(export_model_comparison, runs, destination) if len(runs) == 2
                  else partial(export_evaluation, result, destination))
        self.host.start_job("导出测试结果", lambda progress, cancelled:
                            export(progress=progress, cancelled=cancelled), finish, notify=True)

    def _open_report(self):
        if self.report_path is not None:
            try:
                open_local_path(self.report_path)
            except OSError as error:
                self.host.report_error(f"无法打开评估报告目录：{error}")
