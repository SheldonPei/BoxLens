"""Dataset overview, quality review, batch operations and split preview."""

from collections import Counter
from pathlib import Path
import csv
import tkinter as tk
from tkinter import filedialog

import customtkinter as ctk

from ..data import Cancelled
from ..operations import plan_batch
from ..split import SPLITS, load_groups, plan_split
from .annotation import DockWorkspace
from .common import (
    COLORS, ISSUE_NAMES, SPLIT_NAMES, NumberEntry, Page, Table, button, card, check,
    choose_files, combo, entry, label,
)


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
        self.host = host
        welcome = card(self.body)
        welcome.pack(fill="x")
        self.caption = label(welcome, "打开数据集开始工作", kind="section", anchor="w")
        self.caption.pack(fill="x", padx=16, pady=(12, 0))
        self.description = label(welcome, "支持 YOLO data.yaml，或含 images 和 classes.txt 的目录。", kind="muted", anchor="w")
        self.description.pack(fill="x", padx=16, pady=(0, 8))
        actions = ctk.CTkFrame(welcome, fg_color="transparent")
        actions.pack(fill="x", padx=16, pady=(0, 14))
        button(actions, "打开文件夹", host.choose_folder, kind="primary", width=105).pack(side="left")
        button(actions, "选择 data.yaml", host.choose_yaml, width=115).pack(side="left", padx=8)
        button(actions, "自定义路径", host.choose_paths, kind="flat", width=105).pack(side="left")
        stats = ctk.CTkFrame(self.body, fg_color="transparent")
        stats.pack(fill="x", pady=(13, 15))
        self.values = []
        for index, title in enumerate(("图片", "标注框", "负样本", "质检问题")):
            stats.grid_columnconfigure(index, weight=1, uniform="stats")
            tile = card(stats)
            tile.grid(row=0, column=index, sticky="ew", padx=(0, 8) if index < 3 else 0)
            label(tile, title, kind="muted").pack(anchor="w", padx=14, pady=(7, 0))
            value = label(tile, "—", kind="title")
            value.pack(anchor="w", padx=14, pady=(0, 7))
            self.values.append(value)
        label(self.body, "类别分布", kind="section").pack(anchor="w", pady=(0, 5))
        self.table = Table(self.body, ("类别", "图片数", "框数"))
        self.table.pack(fill="both", expand=True)

    def set_dataset(self, dataset):
        self.caption.configure(text=dataset.root.name)
        self.description.configure(text=f"{len(dataset.classes):,} 个类别")
        counts, images = Counter(), Counter()
        for sample in dataset.samples:
            counts.update(box.class_id for box in sample.boxes)
            images.update({box.class_id for box in sample.boxes})
        for item, total in zip(self.values, (len(dataset.samples), sum(counts.values()),
                                            sum(sample.negative for sample in dataset.samples), len(dataset.issues))):
            item.configure(text=f"{total:,}")
        self.table.set_rows((name, images[index], counts[index]) for index, name in enumerate(dataset.classes))


class QualityPage(Page):
    def __init__(self, parent, host):
        super().__init__(parent, "数据质检")
        self.host, self.dataset = host, None
        self.visible = ()
        toggle = button(self.header, "面板 ▾", lambda: self.workspace.menu(toggle), kind="flat")
        toggle.pack(side="right")
        bar = ctk.CTkFrame(self.body, fg_color="transparent")
        bar.pack(fill="x", pady=(0, 10))
        self.filter_value = tk.StringVar(value="所有问题", master=self)
        self.filter = combo(bar, ("所有问题",), variable=self.filter_value, command=self.refresh)
        self.filter.pack(side="left")
        self.duplicates = tk.BooleanVar(master=self)
        check(bar, "检查完全重复的图片", variable=self.duplicates).pack(side="left", padx=12)
        button(bar, "重新扫描", lambda: host.rescan(duplicates=self.duplicates.get())).pack(side="right")
        button(bar, "导出 CSV", self.export).pack(side="right", padx=6)
        self.workspace = DockWorkspace(self.body, host, "quality_layout")
        self.workspace.pack(fill="both", expand=True)
        self.table = Table(self.workspace.center, ("路径", "问题", "行", "说明"), widths=(290, 111, 46, 150))
        self.table.pack(fill="both", expand=True)
        self.table.tree.bind("<<TreeviewSelect>>", self.show_details)
        self.table.tree.bind("<Double-Button-1>", lambda event: self.jump())
        self.table.tree.bind("<Return>", lambda event: self.jump())
        footer = self.workspace.add_side("issue", "问题详情", "right", 233)
        self.details = label(footer, "打开数据集后可查看问题列表。", kind="muted", anchor="nw", justify="left", wraplength=180)
        self.details.pack(fill="both", expand=True, padx=6, pady=(6, 0))
        self.jump_button = button(footer, "定位到标注", self.jump, state="disabled", width=105)
        self.jump_button.pack(fill="x", padx=6, pady=(4, 8))
        footer.bind("<Configure>", lambda event: self.details.configure(wraplength=max(130, event.width - 12)))

    def reset_layout(self):
        self.workspace.reset()

    def apply_preferences(self):
        self.workspace.apply_preferences()

    def set_dataset(self, dataset):
        self.dataset = dataset
        names = ["所有问题", *sorted({ISSUE_NAMES.get(issue.code, issue.code) for issue in dataset.issues})]
        self.filter.configure(values=names)
        if self.filter_value.get() not in names:
            self.filter_value.set(names[0])
        self.refresh()

    def refresh(self, *_):
        name = self.filter_value.get()
        self.visible = tuple(issue for issue in self.dataset.issues
                             if name == "所有问题" or name == ISSUE_NAMES.get(issue.code, issue.code)) if self.dataset else ()
        self.table.set_rows((item.path, ISSUE_NAMES.get(item.code, item.code), item.line, item.message)
                            for item in self.visible)
        self.show_details()

    def current(self):
        keys = self.table.selected_keys()
        return self.visible[keys[0]] if keys else None

    def show_details(self, *_):
        issue = self.current()
        self.details.configure(text=issue.message if issue else f"{len(self.visible):,} 条问题")
        self.jump_button.configure(state="normal" if issue and issue.sample_key else "disabled")

    def jump(self):
        issue = self.current()
        if issue and issue.sample_key:
            self.host.show_issue(issue)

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
        super().__init__(parent, "批量操作")
        self.host, self.dataset, self.plan = host, None, None
        self.selection = ()
        button(self.header, "操作历史", host.show_history).pack(side="right")
        self.workspace = DockWorkspace(self.body, host, "batch_layout", vertical=True)
        self.workspace.pack(fill="both", expand=True)
        panels = button(self.header, "面板 ▾", lambda: self.workspace.menu(panels), kind="flat")
        panels.pack(side="right", padx=7)
        form = self.workspace.add_side("options", "操作参数", "top", 170)
        form.grid_columnconfigure((1, 3), weight=1, uniform="batch")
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
            row, side = divmod(index, 2)
            col = side * 2
            caption = label(form, title, kind="muted")
            caption.grid(row=row, column=col, padx=(13, 6), pady=5, sticky="w")
            control.grid(row=row, column=col + 1, padx=(0, 12), pady=5, sticky="ew")
            self.fields[control] = caption
        self.name.bind("<KeyRelease>", self.invalidate)
        self.order.bind("<KeyRelease>", self.invalidate)
        self.pick = button(form, "选择多个文件…", self.choose, width=126)
        self.pick.grid(row=3, column=1, sticky="w", pady=(3, 9))
        self.count = label(form, kind="muted")
        self.count.grid(row=3, column=3, sticky="w")
        bar = ctk.CTkFrame(self.workspace.center, fg_color="transparent")
        bar.pack(fill="x", pady=(0, 8))
        self.run = button(bar, "生成预览", self.preview, kind="primary")
        self.run.pack(side="left")
        self.caption = label(bar, kind="muted", anchor="w")
        self.caption.pack(side="left", fill="x", expand=True, padx=10)
        self.write = button(bar, "就地应用", lambda: self.apply(True), kind="danger")
        self.write.pack(side="right")
        self.copy = button(bar, "导出副本", lambda: self.apply(False))
        self.copy.pack(side="right", padx=6)
        self.table = Table(self.workspace.center, ("图片", "原框数", "新框数", "计划变更"), widths=(360, 73, 73, 220))
        self.table.pack(fill="both", expand=True)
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
        mapping = " · " + "，".join(f"{old} → {new}" for old, new in plan.mapping) if plan.mapping else ""
        self.caption.configure(text=plan_caption(plan) + mapping)
        self.write.configure(state="normal" if plan.changes and plan.action not in GLOBAL else "disabled")
        self.copy.configure(state="normal" if plan.changes or plan.classes != self.dataset.classes else "disabled")

    def apply(self, inplace):
        if self.plan:
            self.host.apply_batch(self.plan, inplace=inplace)


class SplitPage(Page):
    def __init__(self, parent, host):
        super().__init__(parent, "数据集划分", "预览训练、验证和测试集，再导出独立的数据集副本。")
        self.host, self.dataset, self.plan = host, None, None
        self.workspace = DockWorkspace(self.body, host, "split_layout", vertical=True)
        self.workspace.pack(fill="both", expand=True)
        panels = button(self.header, "面板 ▾", lambda: self.workspace.menu(panels), kind="flat")
        panels.pack(side="right")
        self.options = self.workspace.add_side("options", "划分参数", "top", 179)
        self.ratios = []
        for index, (title, default) in enumerate(zip(("训练集 (%)", "验证集 (%)", "测试集 (%)", "随机种子"), (80, 10, 10, 42))):
            self.options.grid_columnconfigure(index, weight=1, uniform="split")
            label(self.options, title, kind="muted", anchor="w").grid(
                row=0, column=index, sticky="ew", padx=12, pady=(9, 2))
            field = NumberEntry(self.options, default, minimum=0, maximum=100 if index < 3 else 2**31 - 1)
            field.grid(row=1, column=index, sticky="ew", padx=12, pady=(0, 8))
            field.variable.trace_add("write", self.invalidate)
            if index < 3:
                self.ratios.append(field)
            else:
                self.seed = field
        self.groups = tk.StringVar(master=self)
        self.groups.trace_add("write", self.invalidate)
        group = ctk.CTkFrame(self.options, fg_color="transparent")
        group.grid(row=2, column=0, columnspan=4, sticky="ew", padx=12, pady=(1, 7))
        self.group_path = entry(group)
        self.group_path.insert(0, "分组 CSV（可选）")
        self.group_path.configure(state="readonly")
        self.group_path.pack(side="left", fill="x", expand=True)
        self.groups.trace_add("write", self._display_group_path)
        button(group, "分组 CSV…", self.choose_groups, width=110).pack(side="left", padx=6)
        button(group, "清除", lambda: self.groups.set(""), kind="flat", width=55).pack(side="left")
        self.include = tk.BooleanVar(master=self, value=True)
        check(self.options, "纳入尚未复核的无框图片", variable=self.include, command=self.invalidate).grid(
            row=3, column=0, columnspan=4, sticky="w", padx=12, pady=(0, 9))
        self.commands = ctk.CTkFrame(self.workspace.center, fg_color="transparent")
        self.commands.pack(fill="x", pady=10)
        self.run = button(self.commands, "生成划分预览", self.preview, kind="primary", width=122, state="disabled")
        self.run.pack(side="left")
        self.caption = label(self.commands, "打开数据集后即可预览。", kind="muted", anchor="w")
        self.caption.pack(side="left", fill="x", expand=True, padx=10)
        self.export = button(self.commands, "导出数据集…", lambda: host.save_split(self.plan), state="disabled", width=117)
        self.export.pack(side="right")
        self.summary = Table(self.workspace.center, ("集合", "图片数", "占比", "框数", "覆盖类别", "负样本"),
                             (130, 75, 75, 75, 100, 90))
        self.summary.configure(height=137)
        self.summary.pack(fill="x", pady=(0, 8))
        self.summary.pack_propagate(False)
        self.summary.grid_propagate(False)
        self.files = Table(self.workspace.center, ("图片", "集合", "组标识 / 排除原因"), (370, 106, 211))
        self.files.pack(fill="both", expand=True)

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
        self.summary.set_rows(())
        self.files.set_rows(())
        self.export.configure(state="disabled")
        self.caption.configure(text="比例合计为 100。测试集可填 0。" if self.dataset else "打开数据集后即可预览。")

    def choose_groups(self):
        path = filedialog.askopenfilename(parent=self, title="选择分组 CSV（列名为 path 和 group）",
                                          filetypes=[("CSV", "*.csv")])
        if path:
            self.groups.set(path)

    def _display_group_path(self, *_):
        self.group_path.configure(state="normal")
        self.group_path.delete(0, "end")
        self.group_path.insert(0, self.groups.get() or "分组 CSV（可选）")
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

        def work(progress, cancelled):
            if cancelled():
                raise Cancelled("划分已取消。")
            return plan_split(dataset, ratios, seed, load_groups(Path(source)) if source else None, include)

        self.host.start_job("生成划分预览", work, self.show_plan)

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
        self.files.set_rows([
            *((item.sample.key, SPLIT_NAMES[item.split], item.group) for item in plan.entries),
            *((key, "排除", reason) for key, reason in plan.excluded),
        ])
        missing = f" · {plan.missing_groups:,} 张未匹配组" if plan.missing_groups else ""
        self.caption.configure(text=f"纳入 {len(plan.entries):,} 张 · 排除 {len(plan.excluded):,} 张{missing}")
        self.export.configure(state="normal")
