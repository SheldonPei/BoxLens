"""Local YOLO model selection, prediction review, and write previews."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
import tkinter as tk
from tkinter import filedialog

import customtkinter as ctk

from ..inference import map_predictions, predict_dataset, propose_mapping
from ..operations import plan_predictions
from .annotation import DockWorkspace
from .canvas import Canvas
from .common import COLORS, NumberEntry, Page, Table, button, card, check, choose_files, combo, dialog, entry, frame, label


SCOPES = ("待标注图片", "标注页当前筛选", "整个数据集", "自选文件")


class AIPage(Page):
    def __init__(self, parent, host):
        super().__init__(parent, "AI 标注")
        self.host = host
        self.dataset = self.result = None
        self.mapping = {}
        self.selected_files = ()
        self.result_files = None
        self.rejected = {}
        self.current_item = None
        self.predictions = {}
        self._generation = 0

        self.predict_button = button(self.header, "运行预测", self.predict, kind="primary", width=99)
        self.predict_button.pack(side="right")
        panels = button(self.header, "面板 ▾", lambda: self.workspace.menu(panels), kind="flat", width=67)
        panels.pack(side="right", padx=(0, 8))
        self._config_panel()

        self.workspace = DockWorkspace(self.body, host, "ai_layout")
        self.workspace.pack(fill="both", expand=True)
        stage = card(self.workspace.center)
        stage.pack(fill="both", expand=True)
        canvas_tools = frame(stage)
        canvas_tools.pack(fill="x", padx=7, pady=(3, 2))
        button(canvas_tools, "适应画布", lambda: self.canvas.fit(), kind="flat", width=70, height=29).pack(side="right")
        self.caption = label(canvas_tools, kind="caption", anchor="w", width=1)
        self.caption.pack(side="left", fill="x", expand=True, padx=4)
        self.canvas = Canvas(stage, read_only=True)
        self.canvas.pack(fill="both", expand=True, padx=5, pady=(0, 5))

        samples_panel = self.workspace.add_side("samples", "预测图片", "left", 215)
        label(samples_panel, "搜索预测图片", kind="field", anchor="w").pack(fill="x", pady=(0, 2))
        self.search_value = tk.StringVar(master=self)
        self.search_value.trace_add("write", self._filter_results)
        self.search = entry(samples_panel, textvariable=self.search_value,
                            placeholder_text="搜索预测图片", width=1)
        self.search.pack(fill="x", pady=(0, 6))
        self.samples = Table(samples_panel, ("图片", "候选框"), (114, 54), empty="暂无预测结果")
        self.samples.pack(fill="both", expand=True)
        self.samples.tree.bind("<<TreeviewSelect>>", self._sample_selected)
        candidates_panel = self.workspace.add_side("candidates", "候选框", "right", 226, minimum=205)
        review = frame(candidates_panel)
        review.pack(side="bottom", fill="x")
        self.mapping_button = button(review, "类别映射…", self.edit_mapping, width=91)
        self.mapping_button.pack(side="left")
        self.skipped_button = button(review, "跳过详情", self.show_skipped, kind="flat", width=76)
        self.skipped_button.pack(side="right")
        label(candidates_panel, "点击勾选列或按空格切换", kind="caption", anchor="w").pack(
            side="bottom", fill="x", padx=3, pady=(4, 3))
        self.candidates = Table(candidates_panel, ("采用", "类别", "置信度"), (45, 75, 58), empty="暂无候选框")
        self.candidates.tree.column("0", stretch=False)
        self.candidates.tree.column("1", stretch=True)
        self.candidates.pack(fill="both", expand=True)
        self.candidates.tree.bind("<Button-1>", self._candidate_click)
        self.candidates.tree.bind("<space>", self._candidate_key)

        footer = card(self.body)
        footer.pack(fill="x", pady=(10, 0))
        self.preview_button = button(footer, "预览写入…", self.prepare, kind="primary", width=101)
        self.preview_button.pack(side="right", padx=9, pady=8)
        self.append = tk.BooleanVar(master=self, value=False)
        check(footer, "追加到已有标注", variable=self.append).pack(side="left", padx=(12, 9))
        self.only_current = tk.BooleanVar(master=self, value=False)
        check(footer, "仅当前图片", variable=self.only_current, width=95).pack(side="left")
        self.choose_results = button(footer, "选择写入图片…", self.choose_result_files, width=112)
        self.choose_results.pack(side="left", padx=7)
        self.show_manual = tk.BooleanVar(master=self, value=True)
        check(footer, "显示现有标注", variable=self.show_manual, width=106,
              command=self._draw_existing).pack(side="right", padx=(3, 6))
        self.apply_preferences()
        self._reset()

    def _config_panel(self):
        controls = card(self.body)
        controls.pack(fill="x", pady=(0, 11))
        controls.grid_columnconfigure(1, weight=1)
        label(controls, "检测模型", kind="field").grid(row=0, column=0, padx=(13, 8))
        self.model = tk.StringVar(master=self)
        self.model_file = entry(controls, state="readonly", textvariable=self.model, width=1)
        self.model_file.grid(row=0, column=1, sticky="ew", pady=(10, 7))
        button(controls, "导入 PT / ONNX…", self.choose_model, width=128).grid(row=0, column=2, padx=(8, 10), pady=(10, 7))

        parameters = frame(controls)
        parameters.grid(row=1, column=0, columnspan=3, sticky="ew", padx=(13, 10), pady=(0, 10))
        self.scope = combo(parameters, SCOPES, width=131, command=self._reset)
        self.scope.set(SCOPES[0])
        self.confidence = NumberEntry(parameters, .25, minimum=.01, maximum=1, step=.05, decimals=2, width=56)
        self.iou = NumberEntry(parameters, .70, minimum=.01, maximum=1, step=.05, decimals=2, width=56)
        self.image_size = NumberEntry(parameters, 640, minimum=32, maximum=2048, step=32, width=57)
        for name, field in (
            ("预测范围", self.scope), ("置信度", self.confidence), ("NMS IoU", self.iou), ("推理尺寸", self.image_size),
        ):
            label(parameters, name, kind="field").pack(side="left", padx=(0, 6))
            field.pack(side="left", padx=(0, 10))
        self.select_files = button(parameters, "选择图片…", self.choose_files, width=96)
        self.select_files.pack(side="right")
        for field in (self.confidence, self.iou, self.image_size):
            field.variable.trace_add("write", self._reset)

    def apply_preferences(self):
        self.workspace.apply_preferences()
        self.canvas.apply_preferences(self.host.settings)

    def reset_layout(self):
        self.workspace.reset()

    def set_dataset(self, dataset):
        if self.dataset is None or self.dataset.source != dataset.source:
            self.selected_files = ()
        else:
            selected = set(self.selected_files)
            self.selected_files = tuple(sample.key for sample in dataset.samples if sample.key in selected)
        self.dataset = dataset
        self._reset()

    def _reset(self, *_args):
        self._generation += 1
        self.result = self.result_files = None
        self.mapping.clear()
        self.rejected.clear()
        self.predictions.clear()
        self.search_value.set("")
        self.samples.set_rows([])
        self._display_item(None, "运行预测后可复核候选框。" if self.dataset else "打开数据集后可运行本地模型。")
        for control in (self.mapping_button, self.preview_button, self.choose_results, self.skipped_button, self.search):
            control.configure(state="disabled")
        self.choose_results.configure(text="选择写入图片…")
        self.select_files.configure(
            state="normal" if self.dataset is not None else "disabled",
            text=f"选择图片（{len(self.selected_files):,}）…" if self.selected_files else "选择图片…",
        )
        enabled = self.dataset is not None and bool(self.model.get()) and (
            self.scope.get() != SCOPES[3] or bool(self.selected_files))
        self.predict_button.configure(state="normal" if enabled else "disabled")
        if self.dataset is None:
            status = "打开数据集以开始预测。"
        elif not self.model.get():
            status = "导入已训练的 YOLO 检测模型。"
        else:
            status = "候选框经复核后可写入标签。"
        self.caption.configure(text=status)

    def set_model(self, path):
        self.model.set(str(path))
        self._reset()

    def choose_model(self):
        path = filedialog.askopenfilename(parent=self.winfo_toplevel(), title="导入 YOLO 检测模型",
                                          filetypes=(("YOLO 检测模型", "*.pt *.onnx"),))
        if path:
            self.set_model(path)

    def choose_files(self):
        if self.dataset is None:
            return
        selected = choose_files(self, self.dataset.samples, self.selected_files)
        if selected is not None:
            self.selected_files = selected
            self.scope.set(SCOPES[3])
            self._reset()

    def choose_result_files(self):
        if self.result is None:
            return
        candidates = [item.sample for item in self.result.predictions if item.boxes]
        checked = self.result_files if self.result_files is not None else (sample.key for sample in candidates)
        chosen = choose_files(self, candidates, checked)
        if chosen is not None:
            self.result_files = set(chosen)
            self.only_current.set(False)
            self.choose_results.configure(text=f"写入图片（{len(chosen):,}）…")

    def predict(self):
        if self.dataset is None or not self.model.get():
            return
        if getattr(self.host, "busy", False):
            self.host.notice("另一个任务正在运行。可在任务中心查看进度。")
            return
        path = Path(self.model.get())
        try:
            confidence, iou, image_size = (field.value() for field in (self.confidence, self.iou, self.image_size))
        except ValueError as error:
            self.host.report_error(str(error))
            return
        samples = self.dataset.samples
        scope = self.scope.get()
        if scope == SCOPES[0]:
            samples = tuple(sample for sample in samples if not sample.boxes and not sample.negative)
        elif scope in (SCOPES[1], SCOPES[3]):
            keys = (self.host.annotation.visible_keys if scope == SCOPES[1] else set(self.selected_files))
            samples = tuple(sample for sample in samples if sample.key in keys)
        if not samples:
            self.host.notice("当前范围没有可预测的图片。")
            return
        if path.suffix.casefold() == ".pt" and not self.host.confirm_checkpoint(path):
            return
        generation = self._generation

        def work(progress, cancelled):
            return predict_dataset(path, samples, confidence=confidence, iou=iou, image_size=image_size,
                                   progress=progress, cancelled=cancelled)

        def done(result):
            if generation == self._generation:
                self._show_results(result)

        self.host.start_job("运行本地模型", work, done, notify=True)

    def _show_results(self, result):
        self.result = result
        self.result_files = None
        self.rejected.clear()
        self.predictions = {item.sample.key: item for item in result.predictions}
        self.mapping = propose_mapping(result.model_classes, self.dataset.classes)
        self.choose_results.configure(text="选择写入图片…")
        self.search_value.set("")
        self._filter_results()
        for control, state in (
            (self.search, bool(result.predictions)), (self.mapping_button, bool(result.model_classes)),
            (self.preview_button, any(item.boxes for item in result.predictions)),
            (self.choose_results, any(item.boxes for item in result.predictions)),
            (self.skipped_button, bool(result.skipped)),
        ):
            control.configure(state="normal" if state else "disabled")
        self._caption()

    def _caption(self):
        count = sum(len(item.boxes) for item in self.result.predictions)
        skipped = f"  ·  跳过 {len(self.result.skipped):,} 张" if self.result.skipped else ""
        self.caption.configure(
            text=f"{len(self.result.predictions):,} 张  ·  {count:,} 个候选框"
                 f"  ·  已映射 {len(self.mapping)}/{len(self.result.model_classes)} 类{skipped}")

    def _filter_results(self, *_args):
        if self.result is None:
            return
        query = self.search_value.get().strip().casefold()
        items = {key: item for key, item in self.predictions.items() if query in key.casefold()}
        self.samples.set_rows(((key, len(item.boxes)) for key, item in items.items()), items)
        current = self.current_item.sample.key if self.current_item else None
        selected = current if current in items else next(iter(items), None)
        if selected:
            self.samples.select(selected)
            self._display_item(items[selected])
        else:
            self._display_item(None, "当前搜索没有匹配的预测图片。" if query else "模型没有返回可查看的图片。")

    def _sample_selected(self, _event):
        keys = self.samples.selected_keys()
        if keys and keys[0] in self.predictions:
            self._display_item(self.predictions[keys[0]])

    def _display_item(self, item, message=""):
        if item is not None and item is self.current_item:
            return
        self.current_item = item
        self.canvas.set_image(item.sample.image_path if item else None, self.dataset.classes if self.dataset else ())
        if not self.canvas.has_image:
            self.canvas.set_empty_message("无法读取此图片。" if item else message)
        self._draw_existing()
        self.candidates.set_rows(
            (self._candidate_row(item, index) for index in range(len(item.boxes))) if item else (),
        )
        self._draw_candidates()

    def _draw_existing(self):
        item = self.current_item
        self.canvas.set_boxes(item.sample.boxes if item and self.show_manual.get() else ())

    def _draw_candidates(self):
        item = self.current_item
        if item is not None:
            rejected = self.rejected.get(item.sample.key, ())
            self.canvas.set_candidates((box for index, box in enumerate(item.boxes) if index not in rejected),
                                       self.result.model_classes)

    def _candidate_row(self, item, index):
        box = item.boxes[index]
        chosen = index not in self.rejected.get(item.sample.key, ())
        return ("☑" if chosen else "☐", Canvas._class_name(self.result.model_classes, box.class_id), f"{box.score:.1%}")

    def _candidate_click(self, event):
        tree = self.candidates.tree
        iid = tree.identify_row(event.y)
        if iid and tree.identify_column(event.x) == "#1":
            tree.selection_set(iid)
            tree.focus_set()
            self._toggle_candidate(self.candidates.keys[iid])
            return "break"

    def _candidate_key(self, _event):
        keys = self.candidates.selected_keys()
        if keys:
            self._toggle_candidate(keys[0])
        return "break"

    def _toggle_candidate(self, index):
        if self.current_item is not None:
            key = self.current_item.sample.key
            self._set_candidate(key, index, index in self.rejected.get(key, ()))

    def _set_candidate(self, key, index, chosen):
        rejected = self.rejected.setdefault(key, set())
        if chosen:
            rejected.discard(index)
        else:
            rejected.add(index)
        if self.current_item is not None and self.current_item.sample.key == key:
            self.candidates.tree.item(str(index), values=self._candidate_row(self.current_item, index))
            self._draw_candidates()

    def show_skipped(self):
        if self.result is None or not self.result.skipped:
            return
        window = dialog(self, "跳过的预测图片", "710x405")
        page = Page(window, "跳过的预测图片")
        page.pack(fill="both", expand=True)
        listing = Table(page.body, ("图片", "跳过原因"), (230, 365))
        listing.set_rows(self.result.skipped)
        listing.pack(fill="both", expand=True)
        button(page.header, "关闭", window.destroy).pack()

    def edit_mapping(self):
        if self.result is None or not self.result.model_classes:
            return
        window = dialog(self, "模型类别映射", "570x435")
        window.minsize(480, 300)
        page = Page(window, "模型类别映射")
        page.pack(fill="both", expand=True)
        fields = {}
        surface = card(page.body)
        surface.pack(fill="both", expand=True)
        controls = ctk.CTkScrollableFrame(surface, fg_color="transparent", corner_radius=0,
                                          scrollbar_button_color=COLORS["line"], scrollbar_button_hover_color=COLORS["muted"])
        controls.pack(fill="both", expand=True, padx=5, pady=5)
        controls.columnconfigure(0, weight=1)
        label(controls, "模型类别", kind="field").grid(row=0, column=0, sticky="w", padx=9, pady=(5, 2))
        label(controls, "数据集类别", kind="field").grid(row=0, column=1, sticky="w", padx=9, pady=(5, 2))
        choices = ["跳过", *(f"{index} · {name}" for index, name in enumerate(self.dataset.classes))]
        for index, name in enumerate(self.result.model_classes):
            label(controls, f"{index} · {name}", anchor="w", width=1).grid(
                row=index + 1, column=0, sticky="ew", padx=9, pady=4)
            field = combo(controls, choices, width=175)
            target = self.mapping.get(index)
            field.set(choices[target + 1] if target is not None else choices[0])
            field.grid(row=index + 1, column=1, sticky="e", padx=9, pady=4)
            fields[index] = field

        def apply():
            lookup = {name: index for index, name in enumerate(choices[1:])}
            self.mapping = {key: lookup[field.get()] for key, field in fields.items() if field.get() in lookup}
            self._caption()
            window.destroy()

        button(page.header, "应用映射", apply, kind="primary").pack(side="right")
        button(page.header, "取消", window.destroy, kind="flat", width=55).pack(side="right", padx=(0, 5))
        window.bind("<Escape>", lambda _event: window.destroy())
        window.update_idletasks()
        window.grab_set()

    def prepare(self):
        if self.result is None:
            return
        if self.only_current.get():
            if self.current_item is None:
                self.host.notice("先选择要应用候选框的图片。")
                return
            items = (self.current_item,)
        elif self.result_files is not None:
            items = tuple(item for item in self.result.predictions if item.sample.key in self.result_files)
            if not items:
                self.host.notice("请先勾选要写入的图片。")
                return
        else:
            items = self.result.predictions
        retained = []
        for item in items:
            rejected = self.rejected.get(item.sample.key)
            if rejected:
                item = replace(item, boxes=tuple(box for index, box in enumerate(item.boxes) if index not in rejected))
            retained.append(item)
        result = replace(self.result, predictions=tuple(retained))
        append, mapping, dataset = self.append.get(), dict(self.mapping), self.dataset

        def work(progress, cancelled):
            updates = map_predictions(result, mapping, class_count=len(dataset.classes), append=append)
            return plan_predictions(dataset, updates, progress=progress, cancelled=cancelled)

        self.host.start_job("生成 AI 标签预览", work, self.host.show_ai_preview)
