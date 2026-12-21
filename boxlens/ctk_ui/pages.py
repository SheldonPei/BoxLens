"""Dataset overview, quality review, batch operations and split preview."""

from collections import Counter
from pathlib import Path
import csv
import tkinter as tk
from tkinter import filedialog

import customtkinter as ctk

from ..data import Cancelled
from ..operations import plan_batch
from ..split import Assignment, SPLITS, SplitPlan, find_similar_images, find_split_duplicates, load_groups, plan_split
from .annotation import DockWorkspace
from .common import (
    COLORS, ISSUE_NAMES, SPLIT_NAMES, NumberEntry, Page, Table,
    button, card, check, choose_files, combo, dialog, entry, font, frame, label,
)
from .environment import EnvironmentPanel
from .graphics import dataset_art, icon


ACTIONS = {
    "删除指定类别的框": "drop_class", "批量更改框类别": "reclassify",
    "清空标签文件": "clear", "删除整个标签文件": "delete_file",
    "更改类别名称": "rename_class", "合并类别": "merge_classes", "重排类别编号": "reorder_classes",
}
GLOBAL = {"rename_class", "merge_classes", "reorder_classes"}


def operation_name(value):
    return next((name for name, action in ACTIONS.items() if action == value),
                {"edit": "手工标注", "ai": "AI 标注"}.get(value, value))


def plan_caption(plan):
    before = sum(change.before_count for change in plan.changes)
    after = sum(change.after_count for change in plan.changes)
    return f"影响 {len(plan.changes):,} 张图片 · 标注框 {before:,} → {after:,} · 跳过 {len(plan.skipped):,} 项"


def preview_rows(plan):
    for change in plan.changes:
        action = "删除文件" if change.after is None else "更新标签"
        if any(issue.code == "read_only_label" for issue in change.sample.issues):
            action += " · 仅可导出副本"
        yield change.sample.key, change.before_count, change.after_count, action
    yield from ((key, "", "", reason) for key, reason in plan.skipped)


class OverviewPage(Page):
    def __init__(self, parent, host):
        super().__init__(parent, "项目概览")
        self.environment_button = button(self.header, "环境检测",
                                         lambda: self.environment.run(self.environment_button), width=98)
        self.environment_button.pack(side="right")
        self.body.grid_columnconfigure(0, weight=1)
        self.body.grid_rowconfigure(1, weight=2)
        self.welcome = frame(self.body)
        self.welcome.grid(row=0, column=0, sticky="ew")
        hero = card(self.welcome, fg_color=COLORS["selected"], corner_radius=12)
        hero.pack(fill="x")
        hero.grid_columnconfigure(0, weight=1)
        intro = frame(hero)
        intro.grid(row=0, column=0, sticky="w", padx=(28, 12), pady=28)
        label(intro, "打开数据集", font=font(34, "bold"), height=48).pack(anchor="w")
        label(intro, "选择 YOLO 配置文件，或打开含 images/ 和 classes.txt 的目录。",
              kind="muted", justify="left", anchor="w", wraplength=353).pack(anchor="w", pady=(8, 22))
        actions = frame(intro)
        actions.pack(anchor="w")
        button(actions, "打开文件夹", host.choose_folder, kind="primary", width=111, height=38).pack(side="left")
        button(actions, "选择 data.yaml", host.choose_yaml, width=115, height=38).pack(side="left", padx=8)
        button(intro, "自定义数据路径  →", host.choose_paths, kind="flat", anchor="w", width=124,
               text_color=COLORS["primary"], border_spacing=0).pack(anchor="w", pady=(7, 0))
        label(hero, image=dataset_art()).grid(row=0, column=1, padx=(0, 25), pady=19)

        shortcuts = frame(self.welcome)
        shortcuts.pack(fill="x", pady=(16, 0))
        for column, (key, name, description) in enumerate((
            ("annotation", "手工标注", "绘制和编辑目标框"),
            ("quality", "数据质检", "检查图片和标签问题"),
            ("training", "模型训练", "使用本地权重微调 YOLO"),
        )):
            shortcuts.grid_columnconfigure(column, weight=1, uniform="shortcut")
            tile = card(shortcuts)
            tile.grid(row=0, column=column, sticky="nsew", padx=(0, 10) if column < 2 else 0)
            button(tile, f"{name}  →", lambda key=key: host.show_page(key), kind="flat", image=icon(key, 19),
                   anchor="w", border_spacing=3, font=font(15, "bold")).pack(fill="x", padx=12, pady=(10, 2))
            label(tile, description, kind="caption", anchor="w").pack(fill="x", padx=15, pady=(0, 12))

        self.environment = EnvironmentPanel(self.body, host)
        self.environment.grid(row=1, column=0, pady=(16, 0), sticky="nsew")
        self.summary = frame(self.body)
        stats = frame(self.summary)
        stats.pack(fill="x", pady=(0, 15))
        self.values = []
        for index, (title, symbol) in enumerate((("图片", "image"), ("标注框", "annotation"),
                                                 ("已确认负样本", "quality"), ("质检问题", "tasks"))):
            stats.grid_columnconfigure(index, weight=1, uniform="stats")
            tile = card(stats)
            tile.grid(row=0, column=index, sticky="ew", padx=(0, 10) if index < 3 else 0)
            heading = frame(tile)
            heading.pack(fill="x", padx=15, pady=(12, 4))
            label(heading, image=icon(symbol, 16)).pack(side="left", padx=(0, 7))
            label(heading, title, kind="caption").pack(side="left")
            value = label(tile, kind="metric")
            value.pack(anchor="w", padx=15, pady=(0, 10))
            self.values.append(value)

        content = frame(self.summary)
        content.pack(fill="both", expand=True)
        content.grid_columnconfigure(0, weight=1)
        content.grid_rowconfigure(0, weight=1)
        distribution = card(content)
        distribution.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        label(distribution, "类别分布", kind="section").pack(anchor="w", padx=15, pady=(12, 8))
        self.table = Table(distribution, ("类别", "图片数", "框数"), (230, 88, 88), empty="数据集暂无类别")
        self.table.pack(fill="both", expand=True, padx=12, pady=(0, 12))

        progress = card(content, width=253)
        progress.grid(row=0, column=1, sticky="nsew")
        progress.pack_propagate(False)
        label(progress, "标注进度", kind="section").pack(anchor="w", padx=16, pady=(12, 10))
        self.coverage = label(progress, kind="metric")
        self.coverage.pack(anchor="w", padx=16)
        self.coverage_bar = ctk.CTkProgressBar(progress, height=7, progress_color=COLORS["primary"],
                                               fg_color=COLORS["line"])
        self.coverage_bar.pack(fill="x", padx=16, pady=(9, 7))
        self.coverage_label = label(progress, kind="caption", justify="left", anchor="w", wraplength=214)
        self.coverage_label.pack(fill="x", padx=16, pady=(0, 16))
        frame(progress, fg_color=COLORS["line"], height=1).pack(fill="x", padx=16)
        label(progress, "各集合图片数", kind="field").pack(anchor="w", padx=16, pady=(12, 3))
        self.splits = {}
        for key in SPLIT_NAMES:
            row = frame(progress)
            row.pack(fill="x", padx=16, pady=2)
            label(row, SPLIT_NAMES[key], kind="caption").pack(side="left")
            self.splits[key] = label(row, kind="field")
            self.splits[key].pack(side="right")

    def set_dataset(self, dataset):
        self.welcome.grid_remove()
        self.body.grid_rowconfigure(0, weight=3)
        self.summary.grid(row=0, column=0, sticky="nsew")
        counts, images, splits = Counter(), Counter(), Counter()
        labeled = negatives = 0
        for sample in dataset.samples:
            counts.update(box.class_id for box in sample.boxes)
            images.update({box.class_id for box in sample.boxes})
            splits[sample.split] += 1
            labeled += sample.label_state == "valid" and not sample.negative
            negatives += sample.negative
        total_images = len(dataset.samples)
        for item, total in zip(self.values, (total_images, sum(counts.values()), negatives, len(dataset.issues))):
            item.configure(text=f"{total:,}")
        self.table.set_rows((name, images[index], counts[index]) for index, name in enumerate(dataset.classes))
        ratio = (labeled + negatives) / total_images if total_images else 0
        self.coverage.configure(text=f"{ratio:.0%}" if total_images else "—")
        self.coverage_bar.set(ratio)
        self.coverage_label.configure(text=f"{labeled + negatives:,} / {total_images:,} 张有有效标签或已确认为负样本")
        for key, widget in self.splits.items():
            widget.configure(text=f"{splits[key]:,}")


class QualityPage(Page):
    def __init__(self, parent, host):
        super().__init__(parent, "数据质检")
        self.host, self.dataset = host, None
        self.visible = ()
        self.scan_button = button(self.header, "完整性扫描", lambda: host.rescan(
            duplicates=self.duplicates.get(), verify_images=True),
                                  kind="primary", state="disabled", width=98)
        self.scan_button.pack(side="right")
        self.export_button = button(self.header, "导出 CSV", self.export, state="disabled", width=93)
        self.export_button.pack(side="right", padx=8)
        self.similarity_button = button(self.header, "相似度检测…", self.open_similarity, state="disabled", width=112)
        self.similarity_button.pack(side="right", padx=(0, 8))
        toggle = button(self.header, "面板 ▾", lambda: self.workspace.menu(toggle), kind="flat", width=67)
        toggle.pack(side="right")

        bar = card(self.body)
        bar.pack(fill="x", pady=(0, 12))
        self.filter_value = tk.StringVar(value="所有问题", master=self)
        label(bar, "问题类型", kind="field").pack(side="left", padx=(14, 8))
        self.filter = combo(bar, ("所有问题",), variable=self.filter_value, command=self.refresh, width=154)
        self.filter.pack(side="left", pady=9)
        self.duplicates = tk.BooleanVar(master=self)
        check(bar, "查找内容完全相同的图片", variable=self.duplicates).pack(side="right", padx=14)
        self.workspace = DockWorkspace(self.body, host, "quality_layout")
        self.workspace.pack(fill="both", expand=True)
        listing = card(self.workspace.center)
        listing.pack(fill="both", expand=True)
        heading = frame(listing)
        heading.pack(fill="x", padx=15, pady=(12, 8))
        label(heading, "问题清单", kind="section").pack(side="left")
        self.issue_count = label(heading, kind="caption")
        self.issue_count.pack(side="right")
        self.table = Table(listing, ("路径", "问题", "行", "说明"), (177, 107, 42, 145))
        self.table.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        self.table.tree.bind("<<TreeviewSelect>>", self.show_details)
        self.table.tree.bind("<Double-Button-1>", lambda event: self.jump())
        self.table.tree.bind("<Return>", lambda event: self.jump())
        inspector = self.workspace.add_side("issue", "问题详情", "right", 245, minimum=210)
        self.jump_button = button(inspector, "在标注页打开  →", self.jump, state="disabled", width=132)
        self.jump_button.pack(side="bottom", fill="x", padx=7, pady=(4, 7))
        self.issue_title = label(inspector, kind="section", anchor="nw", justify="left", wraplength=180)
        self.issue_title.pack(fill="x", padx=7, pady=(7, 4))
        self.issue_path = label(inspector, kind="caption", anchor="nw", justify="left", wraplength=180)
        self.issue_path.pack(fill="x", padx=7)
        self.details = label(inspector, kind="muted", anchor="nw", justify="left", wraplength=180)
        self.details.pack(fill="x", padx=7, pady=(10, 7))

        def fit_details(event):
            scale = ctk.ScalingTracker.get_widget_scaling(inspector)
            for widget in (self.issue_title, self.issue_path, self.details):
                widget.configure(wraplength=max(100, round(event.width / scale) - 17))

        inspector.bind("<Configure>", fit_details)
        self.refresh()

    def reset_layout(self):
        self.workspace.reset()

    def apply_preferences(self):
        self.workspace.apply_preferences()

    def set_dataset(self, dataset):
        self.dataset = dataset
        self.scan_button.configure(state="normal")
        self.similarity_button.configure(state="normal")
        names = ["所有问题", *sorted({ISSUE_NAMES.get(issue.code, issue.code) for issue in dataset.issues})]
        self.filter.configure(values=names)
        if self.filter_value.get() not in names:
            self.filter_value.set(names[0])
        self.refresh()

    def refresh(self, *_):
        name = self.filter_value.get()
        self.visible = tuple(issue for issue in self.dataset.issues
                             if name == "所有问题" or name == ISSUE_NAMES.get(issue.code, issue.code)) if self.dataset else ()
        self.table.set_rows((self._display_path(item), ISSUE_NAMES.get(item.code, item.code), item.line, item.message)
                            for item in self.visible)
        self.table.set_empty("打开数据集后可检查图片与标签" if self.dataset is None else "当前筛选无问题")
        self.issue_count.configure(text=f"{len(self.visible):,} 条问题" if self.dataset is not None else "")
        self.export_button.configure(state="normal" if self.visible else "disabled")
        self.show_details()

    def current(self):
        keys = self.table.selected_keys()
        return self.visible[keys[0]] if keys else None

    def _display_path(self, issue):
        try:
            return Path(issue.path).relative_to(self.dataset.root).as_posix()
        except ValueError:
            return issue.path

    def show_details(self, *_):
        issue = self.current()
        self.issue_title.configure(text=ISSUE_NAMES.get(issue.code, issue.code) if issue else "未选择问题")
        path = self._display_path(issue) if issue else ""
        if issue and issue.line is not None:
            path = f"{path}\n第 {issue.line} 行"
        self.issue_path.configure(text=path)
        self.details.configure(text=issue.message if issue else "选择一条问题查看原因。" if self.visible else "")
        self.jump_button.configure(state="normal" if issue and issue.sample_key else "disabled")

    def jump(self):
        issue = self.current()
        if issue and issue.sample_key:
            self.host.show_issue(issue)

    def open_similarity(self):
        if not self.dataset or self.host.busy:
            return
        window = dialog(self, "相似度检测", "610x330")
        page = Page(window, "相似度检测", "选择算法和阈值，扫描当前数据集中的图片配对。")
        page.pack(fill="both", expand=True)
        form = card(page.body)
        form.pack(fill="x", pady=(0, 12))
        form.grid_columnconfigure(1, weight=1)
        methods = {"精确重复（SHA-256）": ("exact", "文件内容完全相同才算匹配", "100"),
                   "感知哈希（pHash）": ("phash", "越小越相似；可发现缩放或轻微变换", "6"),
                   "结构相似度（SSIM）": ("ssim", "越大越相似；适合比较整体结构", "85"),
                   "颜色直方图": ("histogram", "越大越相似；关注色彩分布，不关注位置", "90")}
        method_value = tk.StringVar(master=window, value="感知哈希（pHash）")
        threshold_value = tk.StringVar(master=window, value="6")
        label(form, "算法", kind="field").grid(row=0, column=0, sticky="w", padx=14, pady=12)
        method = combo(form, tuple(methods), variable=method_value, width=285)
        method.grid(row=0, column=1, sticky="ew", padx=14, pady=9)
        label(form, "匹配阈值", kind="field").grid(row=1, column=0, sticky="w", padx=14, pady=9)
        threshold = entry(form, textvariable=threshold_value, width=95)
        threshold.grid(row=1, column=1, sticky="w", padx=14, pady=9)
        hint = label(form, "", kind="caption", anchor="w", justify="left", wraplength=480)
        hint.grid(row=2, column=0, columnspan=2, sticky="ew", padx=14, pady=(0, 12))

        def update_method(*_):
            algorithm, description, default = methods[method_value.get()]
            threshold_value.set(default)
            threshold.configure(state="disabled" if algorithm == "exact" else "normal")
            hint.configure(text=description + ("；范围：0–64。" if algorithm == "phash" else
                                                "；范围：0–100。" if algorithm != "exact" else "。"))

        method_value.trace_add("write", update_method)
        update_method()

        def run():
            algorithm = methods[method_value.get()][0]
            try:
                value = int(threshold_value.get()) if algorithm == "phash" else float(threshold_value.get())
                find_similar_images((), method=algorithm, threshold=value)
            except ValueError as error:
                self.host.notice(f"阈值无效：{error}")
                return
            samples = self.dataset.samples
            window.destroy()
            self.host.start_job("相似度检测", lambda progress, stop:
                                (algorithm, *find_similar_images(samples, method=algorithm, threshold=value,
                                                                 progress=progress, cancelled=stop)), self._show_similarity)

        button(page.header, "开始检测", run, kind="primary", width=100).pack(side="right")
        window.grab_set()

    def _show_similarity(self, result):
        algorithm, pairs, skipped, truncated = result
        window = dialog(self, "相似图片结果", "880x510")
        page = Page(window, "相似图片结果")
        page.pack(fill="both", expand=True)
        summary = f"发现 {len(pairs):,} 对相似图片 · 跳过 {len(skipped):,} 张无法读取的图片"
        if truncated:
            summary += " · 已达到 1,000 对显示上限"
        label(page.body, summary, kind="field").pack(anchor="w", pady=(0, 7))
        metric = "哈希距离（越小越相似）" if algorithm == "phash" else "相似度（%）"
        table = Table(page.body, ("图片 A", "图片 B", metric), (340, 340, 135), empty="当前阈值下未发现相似图片")
        table.pack(fill="both", expand=True)
        table.set_rows(((left.key, right.key, f"{score:.2f}" if metric.endswith("（%）") else int(score))
                        for left, right, score in pairs), range(len(pairs)))

        def inspect(side):
            selected = table.selected_keys()
            if selected and self.host.annotation.focus_sample(pairs[int(selected[0])][side].key):
                window.destroy()
                self.host.show_page("annotation")

        button(page.header, "查看图片 B", lambda: inspect(1), width=100).pack(side="right")
        button(page.header, "查看图片 A", lambda: inspect(0), width=100).pack(side="right", padx=(0, 6))
        window.grab_set()

    def export(self):
        issues = self.visible
        if not issues:
            self.host.notice("当前没有可导出的问题。")
            return
        path = filedialog.asksaveasfilename(parent=self, title="导出质检报告", initialfile="quality_report.csv",
                                           defaultextension=".csv", filetypes=[("CSV", "*.csv")])
        if not path:
            return

        def work(progress, cancelled):
            with open(path, "w", newline="", encoding="utf-8-sig") as stream:
                writer = csv.writer(stream)
                writer.writerow(("路径", "问题", "行", "说明"))
                writer.writerows((issue.path, ISSUE_NAMES.get(issue.code, issue.code), issue.line, issue.message)
                                 for issue in issues)
            return Path(path)

        self.host.start_job("导出质检报告", work, lambda value: self.host.notice(f"已保存到 {value}"), notify=True)


class BatchPage(Page):
    scopes = ("整个数据集", "标注页当前筛选", "自选文件")

    def __init__(self, parent, host):
        super().__init__(parent, "批量操作", "预览标签变更，再写回原数据或导出副本。")
        self.host, self.dataset, self.plan = host, None, None
        self.selection = ()
        self.run = button(self.header, "生成预览", self.preview, kind="primary", width=99)
        self.run.pack(side="right")
        button(self.header, "操作历史", host.show_history).pack(side="right", padx=(0, 8))
        self.workspace = DockWorkspace(self.body, host, "batch_layout")
        self.workspace.pack(fill="both", expand=True)
        panels = button(self.header, "面板 ▾", lambda: self.workspace.menu(panels), kind="flat", width=67)
        panels.pack(side="right")
        form = self.workspace.add_side("options", "操作设置", "left", 257, minimum=232)
        form.grid_columnconfigure(0, weight=1)
        self.action = combo(form, ACTIONS, command=self.invalidate)
        self.scope = combo(form, self.scopes, command=self.invalidate)
        self.source = combo(form, ("",), command=self.invalidate)
        self.target = combo(form, ("",), command=self.invalidate)
        self.name = entry(form, placeholder_text="新的类别名称")
        self.order = entry(form, placeholder_text="例如 2, 0, 1")
        self.fields = {}
        for index, (title, control) in enumerate((("操作", self.action), ("范围", self.scope),
                                                  ("原类别", self.source), ("目标类别", self.target),
                                                  ("新名称", self.name), ("编号顺序", self.order))):
            caption = label(form, title, kind="field")
            caption.grid(row=2 * index, column=0, padx=7, pady=(4, 3), sticky="w")
            control.grid(row=2 * index + 1, column=0, padx=7, pady=(0, 9), sticky="ew")
            self.fields[control] = caption
        self.name.bind("<KeyRelease>", self.invalidate)
        self.order.bind("<KeyRelease>", self.invalidate)
        self.pick = button(form, "选择多个文件…", self.choose, width=125)
        self.pick.grid(row=12, column=0, sticky="ew", padx=7, pady=(4, 3))
        self.count = label(form, kind="caption", anchor="w")
        self.count.grid(row=13, column=0, sticky="ew", padx=7)

        preview = card(self.workspace.center)
        preview.pack(fill="both", expand=True)
        label(preview, "变更预览", kind="section").pack(anchor="w", padx=15, pady=(12, 6))
        self.caption = label(preview, kind="caption", anchor="w", width=1)
        self.caption.pack(fill="x", padx=15, pady=(0, 8))
        self.table = Table(preview, ("图片", "原框数", "新框数", "计划变更"), (185, 67, 67, 153))
        self.table.pack(fill="both", expand=True, padx=12)
        bar = frame(preview)
        bar.pack(fill="x", padx=12, pady=11)
        self.write = button(bar, "就地应用", lambda: self.apply(True), kind="danger")
        self.write.pack(side="right")
        self.copy = button(bar, "导出副本", lambda: self.apply(False))
        self.copy.pack(side="right", padx=(0, 7))
        self.invalidate()

    def reset_layout(self):
        self.workspace.reset()

    def apply_preferences(self):
        self.workspace.apply_preferences()

    def set_dataset(self, dataset):
        if not self.dataset or self.dataset.source != dataset.source:
            self.selection = ()
        else:
            selected = set(self.selection)
            self.selection = tuple(item.key for item in dataset.samples if item.key in selected)
        self.dataset = dataset
        classes = [f"{index} · {name}" for index, name in enumerate(dataset.classes)] or [""]
        for index, control in enumerate((self.source, self.target)):
            control.configure(values=classes)
            control.set(classes[min(index, len(classes) - 1)])
        self.invalidate()

    def choose(self):
        if self.dataset:
            selected = choose_files(self, self.dataset.samples, self.selection)
            if selected is not None:
                self.selection = selected
                self.scope.set(self.scopes[2])
                self.invalidate()

    def invalidate(self, *_):
        self.plan = None
        action = ACTIONS.get(self.action.get(), "drop_class")
        whole = action in GLOBAL
        if whole:
            self.scope.set(self.scopes[0])
        self.scope.configure(state="disabled" if whole else "readonly")
        self.pick.configure(state="normal" if self.dataset and not whole else "disabled")
        for control, visible in (
            (self.source, action in {"drop_class", "reclassify", "rename_class", "merge_classes"}),
            (self.target, action in {"reclassify", "merge_classes"}),
            (self.name, action == "rename_class"), (self.order, action == "reorder_classes"),
        ):
            if visible:
                control.grid()
                self.fields[control].grid()
            else:
                control.grid_remove()
                self.fields[control].grid_remove()
        self.count.configure(text=f"自选 {len(self.selection):,} 张")
        self.run.configure(state="normal" if self.dataset else "disabled")
        self.write.configure(state="disabled")
        self.copy.configure(state="disabled")
        self.caption.configure(text="请先打开数据集。" if not self.dataset else
                               "类别表变更应用于整个数据集。" if whole else "核对预览后再应用。")
        self.table.set_rows(())
        self.table.set_empty("选择操作和范围后生成预览" if self.dataset else "打开数据集后可预览变更")

    def preview(self):
        if self.dataset is None:
            return
        action = ACTIONS.get(self.action.get(), "drop_class")
        key = self.scope.get()
        selected = (tuple(self.host.annotation.visible_keys) if key == self.scopes[1] else
                    self.selection if key == self.scopes[2] else None)
        if selected == ():
            self.host.notice("当前范围没有选中图片。")
            return

        def class_index(control):
            return int(control.get().split(" · ", 1)[0]) if control.get() else None

        try:
            order = [int(item.strip()) for item in self.order.get().replace("，", ",").split(",")] if action == "reorder_classes" else None
        except ValueError:
            self.host.report_error("请输入逗号分隔的原编号。")
            return
        dataset, source, target, name = self.dataset, class_index(self.source), class_index(self.target), self.name.get().strip()

        def work(progress, cancelled):
            return plan_batch(dataset, action, keys=selected, source=source, target=target, name=name,
                              order=order, progress=progress, cancelled=cancelled)

        self.host.start_job("生成批量预览", work, self.show_plan)

    def show_plan(self, plan):
        self.plan = plan
        self.table.set_rows(preview_rows(plan))
        self.table.set_empty("当前范围内无变更")
        mapping = " · " + "，".join(f"{old} → {new}" for old, new in plan.mapping) if plan.mapping else ""
        self.caption.configure(text=plan_caption(plan) + mapping)
        self.write.configure(state="normal" if plan.changes and plan.action not in GLOBAL else "disabled")
        self.copy.configure(state="normal" if plan.changes or plan.classes != self.dataset.classes else "disabled")

    def apply(self, inplace):
        if self.plan:
            self.host.apply_batch(self.plan, inplace=inplace)


class SplitPage(Page):
    def __init__(self, parent, host):
        super().__init__(parent, "数据集划分", "按比例分配训练集、验证集和测试集。")
        self.host, self.dataset, self.plan = host, None, None
        self.manual_changes = set()
        self.workspace = DockWorkspace(self.body, host, "split_layout")
        self.workspace.pack(fill="both", expand=True)
        self.run = button(self.header, "生成预览", self.preview, kind="primary", width=98, state="disabled")
        self.run.pack(side="right")
        self.export = button(self.header, "导出数据集…", lambda: host.save_split(self.plan), state="disabled", width=117)
        self.export.pack(side="right", padx=8)
        panels = button(self.header, "面板 ▾", lambda: self.workspace.menu(panels), kind="flat", width=67)
        panels.pack(side="right")
        self.options = self.workspace.add_side("options", "划分参数", "left", 259, minimum=232)
        self.options.grid_columnconfigure((0, 1), weight=1, uniform="split")
        self.ratios = []
        for index, (title, default) in enumerate(zip(("训练集 (%)", "验证集 (%)", "测试集 (%)", "随机种子"), (80, 10, 10, 42))):
            row, column = divmod(index, 2)
            label(self.options, title, kind="field", anchor="w").grid(
                row=2 * row, column=column, sticky="ew", padx=7, pady=(4, 3))
            field = NumberEntry(self.options, default, minimum=0, maximum=100 if index < 3 else 2**31 - 1, width=1)
            field.grid(row=2 * row + 1, column=column, sticky="ew", padx=7, pady=(0, 9))
            field.variable.trace_add("write", self.invalidate)
            if index < 3:
                self.ratios.append(field)
            else:
                self.seed = field
        self.groups = tk.StringVar(master=self)
        self.groups.trace_add("write", self.invalidate)
        label(self.options, "分组 CSV（可选）", kind="field").grid(row=4, column=0, columnspan=2, sticky="w",
                                                                  padx=7, pady=(8, 3))
        self.group_path = entry(self.options, width=1)
        self.group_path.insert(0, "未选择文件")
        self.group_path.configure(state="readonly")
        self.group_path.grid(row=5, column=0, columnspan=2, sticky="ew", padx=7)
        self.groups.trace_add("write", self._display_group_path)
        group = frame(self.options)
        group.grid(row=6, column=0, columnspan=2, sticky="ew", padx=7, pady=(6, 12))
        button(group, "选择 CSV…", self.choose_groups, width=100).pack(side="left")
        button(group, "清除", lambda: self.groups.set(""), kind="flat", width=52).pack(side="left", padx=5)
        self.include = tk.BooleanVar(master=self, value=True)
        check(self.options, "纳入尚未复核的无框图片", variable=self.include, command=self.invalidate).grid(
            row=7, column=0, columnspan=2, sticky="w", padx=7, pady=(0, 9))
        self.stratify = tk.BooleanVar(master=self, value=False)
        check(self.options, "按类别分层", variable=self.stratify, command=self.invalidate).grid(
            row=8, column=0, columnspan=2, sticky="w", padx=7, pady=(0, 9))

        results = card(self.workspace.center)
        results.pack(fill="both", expand=True)
        header = frame(results)
        header.pack(fill="x", padx=15, pady=(12, 4))
        label(header, "划分结果", kind="section").pack(side="left")
        self.duplicates = button(header, "检查跨集近重复…", self.check_duplicates, width=138, state="disabled")
        self.duplicates.pack(side="right")
        self.caption = label(results, "打开数据集后可生成预览。", kind="caption", anchor="w", width=1)
        self.caption.pack(fill="x", padx=15, pady=(0, 8))
        self.summary = Table(results, ("集合", "图片数", "占比", "框数", "覆盖类别", "负样本"),
                             (75, 62, 57, 52, 77, 64), height=3, empty="暂无划分结果")
        self.summary.pack(fill="x", padx=12)
        label(results, "图片分配", kind="section").pack(anchor="w", padx=15, pady=(12, 5))
        assignment_bar = frame(results)
        assignment_bar.pack(fill="x", padx=12, pady=(0, 7))
        label(assignment_bar, "多选图片后可统一调整；有组标识时会整组移动。双击图片可查看标注。",
              kind="caption", anchor="w").pack(side="left", fill="x", expand=True, padx=(3, 8))
        self.split_target = combo(assignment_bar, tuple(SPLIT_NAMES[key] for key in SPLITS), width=100)
        self.split_target.set(SPLIT_NAMES["val"])
        self.split_target.pack(side="right", padx=(0, 6))
        self.move_button = button(assignment_bar, "调整选中项", self.move_selected, state="disabled", width=100)
        self.move_button.pack(side="right")
        self.files = Table(results, ("图片", "集合", "组标识 / 排除原因"), (170, 79, 161), multiple=True,
                           empty="暂无图片分配")
        self.files.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        self.files.tree.bind("<Double-1>", self.open_selected)

    def reset_layout(self):
        self.workspace.reset()

    def apply_preferences(self):
        self.workspace.apply_preferences()

    def set_dataset(self, dataset):
        if self.dataset and self.dataset.source != dataset.source:
            self.groups.set("")
        self.dataset = dataset
        self.run.configure(state="normal")
        self.invalidate()

    def invalidate(self, *_):
        self.plan = None
        self.manual_changes.clear()
        self.summary.set_rows(())
        self.files.set_rows(())
        self.export.configure(state="disabled")
        self.duplicates.configure(state="disabled")
        self.move_button.configure(state="disabled")
        self.caption.configure(text="比例合计为 100。测试集可填 0。" if self.dataset else "打开数据集后即可预览。")

    def choose_groups(self):
        path = filedialog.askopenfilename(parent=self, title="选择分组 CSV（列名为 path 和 group）",
                                          filetypes=[("CSV", "*.csv")])
        if path:
            self.groups.set(path)

    def _display_group_path(self, *_):
        self.group_path.configure(state="normal")
        self.group_path.delete(0, "end")
        self.group_path.insert(0, self.groups.get() or "未选择文件")
        self.group_path.configure(state="readonly")

    def preview(self):
        if not self.dataset:
            return
        try:
            ratios, seed = tuple(field.value() for field in self.ratios), self.seed.value()
        except ValueError as error:
            self.host.report_error(str(error))
            return
        dataset, include, source = self.dataset, self.include.get(), self.groups.get()
        stratify = self.stratify.get()

        def work(progress, cancelled):
            if cancelled():
                raise Cancelled("划分已取消。")
            return plan_split(dataset, ratios, seed, load_groups(Path(source)) if source else None, include,
                              stratify=stratify, cancelled=cancelled)

        self.host.start_job("生成划分预览", work, self.show_generated_plan)

    def show_generated_plan(self, plan):
        self.manual_changes.clear()
        self.show_plan(plan)

    def show_plan(self, plan):
        self.plan = plan
        results = []
        for group in SPLITS:
            samples = [item.sample for item in plan.entries if item.split == group]
            if not samples:
                continue
            total = sum(len(sample.boxes) for sample in samples)
            classes = {box.class_id for sample in samples for box in sample.boxes}
            results.append((SPLIT_NAMES[group], len(samples), f"{len(samples) / len(plan.entries):.1%}", total,
                            f"{len(classes)} / {len(self.dataset.classes)}", sum(sample.negative for sample in samples)))
        self.summary.set_rows(results)
        self.files.set_rows(
            [*((item.sample.key, SPLIT_NAMES[item.split], item.group) for item in plan.entries),
             *((key, "排除", reason) for key, reason in plan.excluded)],
            [*(item.sample.key for item in plan.entries),
             *(("excluded", key) for key, _reason in plan.excluded)],
        )
        missing = f" · {plan.missing_groups:,} 张未匹配组" if plan.missing_groups else ""
        adjusted = f" · 手动调整 {len(self.manual_changes):,} 张" if self.manual_changes else ""
        self.caption.configure(text=f"纳入 {len(plan.entries):,} 张 · 排除 {len(plan.excluded):,} 张{missing}{adjusted}")
        self.export.configure(state="normal")
        self.duplicates.configure(state="normal")
        self.move_button.configure(state="normal")

    def move_selected(self):
        if self.plan is None or self.host.busy:
            return
        selected = {key for key in self.files.selected_keys() if isinstance(key, str)}
        if not selected:
            return
        target = next(split for split in SPLITS if SPLIT_NAMES[split] == self.split_target.get())
        selected_groups = {item.group for item in self.plan.entries
                           if item.sample.key in selected and item.group}
        move_keys = selected | {item.sample.key for item in self.plan.entries
                                if item.group and item.group in selected_groups}
        changed = {item.sample.key for item in self.plan.entries
                   if item.sample.key in move_keys and item.split != target}
        if not changed:
            return
        entries = tuple(Assignment(item.sample, target if item.sample.key in move_keys else item.split, item.group)
                        for item in self.plan.entries)
        self.manual_changes.update(changed)
        self.show_plan(SplitPlan(entries, self.plan.excluded, self.plan.missing_groups))

    def open_selected(self, _event=None):
        if self.host.busy:
            return
        selected = next((key for key in self.files.selected_keys() if isinstance(key, str)), None)
        if selected and self.host.annotation.focus_sample(selected):
            self.host.show_page("annotation")

    def check_duplicates(self):
        if self.plan is None or self.host.busy:
            return
        entries = self.plan.entries
        self.host.start_job("检查跨集近重复", lambda progress, stop:
                            find_split_duplicates(entries, progress=progress, cancelled=stop), self._show_duplicates)

    def _show_duplicates(self, result):
        pairs, skipped, truncated = result
        window = dialog(self, "跨集近重复", "850x490")
        page = Page(window, "跨集近重复")
        page.pack(fill="both", expand=True)
        summary = f"发现 {len(pairs):,} 对相似图片 · 跳过 {len(skipped):,} 张"
        if truncated:
            summary += f" · 已达到 {len(pairs):,} 对显示上限"
        label(page.body, summary, kind="field").pack(anchor="w", pady=(0, 7))
        table = Table(page.body, ("图片 A", "集合 A", "图片 B", "集合 B", "哈希距离"),
                      (216, 86, 216, 86, 75), empty="当前划分未发现跨集近重复")
        table.pack(fill="both", expand=True)
        table.set_rows(((a.sample.key, SPLIT_NAMES[a.split], b.sample.key, SPLIT_NAMES[b.split], distance)
                        for a, b, distance in pairs), range(len(pairs)))

        def inspect(index):
            selected = table.selected_keys()
            if selected and self.host.annotation.focus_sample(pairs[int(selected[0])][index].sample.key):
                window.destroy()
                self.host.show_page("annotation")

        button(page.header, "查看图片 B", lambda: inspect(1), width=100).pack(side="right")
        button(page.header, "查看图片 A", lambda: inspect(0), width=100).pack(side="right", padx=(0, 6))
