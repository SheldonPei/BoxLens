"""BoxLens application shell and dataset workflow coordination."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSize, QSettings, QStandardPaths, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QKeySequence, QPainter, QShortcut
from PySide6.QtWidgets import (
    QButtonGroup, QDialog, QDialogButtonBox, QFileDialog, QGridLayout, QLabel, QLineEdit,
    QMainWindow, QMenu, QMessageBox, QProgressBar, QPushButton, QStackedWidget, QWidget,
)

from ..data import Cancelled, file_digest, image_signature, refresh_sample_label, scan_dataset
from ..operations import OperationResult, export_batch, history, plan_edit, restore_operation, write_in_place
from ..split import export_dataset
from ..state import Project, load_negatives, save_negatives
from ..training import TrainingResult
from .ai import AIPage
from .activity import ActivityDialog, DesktopNotifications, RESULT_NAMES, progress_count
from .annotation import AnnotationPage
from .common import Jobs, button, column, row, table, text_label
from .github import ModelCatalogPage
from .pages import BatchPage, OverviewPage, QualityPage, SplitPage, plan_caption, preview_rows
from .settings import SettingsDialog
from .theme import Theme, brand, icon
from .training import TrainingPage


class NavButton(QPushButton):
    def __init__(self, key, name, parent):
        super().__init__(name, parent)
        self.key, self.name = key, name
        self.accent = "#005fb8"
        self.setProperty("role", "nav")
        self.setCheckable(True)
        self.setIconSize(QSize(18, 18))
        self.setAccessibleName(name)
        self.setToolTip(name)

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.isChecked():
            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(self.accent))
            painter.drawRoundedRect(1, (self.height() - 16) // 2, 3, 16, 2, 2)
            painter.end()


class PathsDialog(QDialog):
    def __init__(self, parent, location):
        super().__init__(parent)
        self.setWindowTitle("自定义数据路径")
        self.resize(620, 200)
        self.location = location
        layout = column(self, margins=(16, 14, 16, 12), spacing=12)
        self.fields = {}
        inputs = QGridLayout()
        for index, (key, name) in enumerate((
            ("images", "图片目录"), ("labels", "标签目录"), ("classes", "类别表"),
        )):
            label = text_label(name)
            entry = QLineEdit()
            entry.setReadOnly(True)
            label.setBuddy(entry)
            control = button("浏览…", lambda _checked=False, key=key: self._browse(key))
            inputs.addWidget(label, index, 0)
            inputs.addWidget(entry, index, 1)
            inputs.addWidget(control, index, 2)
            self.fields[key] = entry
        inputs.setColumnStretch(1, 1)
        layout.addLayout(inputs)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Open | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.button(QDialogButtonBox.StandardButton.Open).setText("打开")
        self.buttons.button(QDialogButtonBox.StandardButton.Open).setEnabled(False)
        self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)

    def _browse(self, key):
        if key == "classes":
            value, _ = QFileDialog.getOpenFileName(self, "选择类别表", self.location, "类别表 (*.txt *.yaml *.yml)")
        else:
            value = QFileDialog.getExistingDirectory(self, "选择数据目录", self.location)
        if value:
            self.fields[key].setText(value)
            self.buttons.button(QDialogButtonBox.StandardButton.Open).setEnabled(
                all(field.text() for field in self.fields.values())
            )

    def project(self):
        images, labels, classes = (Path(self.fields[key].text()) for key in ("images", "labels", "classes"))
        return Project(images, images, labels, classes)


class HistoryDialog(QDialog):
    def __init__(self, parent, records):
        super().__init__(parent)
        self.setWindowTitle("操作历史")
        self.resize(800, 455)
        self.result_id = None
        self.records = records
        layout = column(self, margins=(16, 14, 16, 12), spacing=10)
        self.view, model = table(("执行时间", "操作", "已写入", "失败", "未处理", "状态"), stretch=0)
        model.set_rows((
            record.timestamp, parent.action_name(record.action), record.applied, record.failed, record.pending,
            "可恢复" if record.restorable else "不可恢复"
        ) for record in records)
        for col, width in ((1, 150), (2, 66), (3, 66), (4, 66)):
            self.view.setColumnWidth(col, width)
        self.view.selectionModel().currentChanged.connect(self._selection)
        layout.addWidget(self.view, 1)
        self.detail = text_label("选择操作查看详情。" if records else "当前项目没有就地写入记录。", "muted", wrap=True)
        layout.addWidget(self.detail)
        actions = row()
        actions.addStretch()
        self.restore = button("恢复所选操作…", self._restore, "primary")
        self.restore.setEnabled(False)
        actions.addWidget(self.restore)
        actions.addWidget(button("关闭", self.reject))
        layout.addLayout(actions)

    def _selection(self, index, previous):
        record = self.records[index.row()] if index.isValid() else None
        self.restore.setEnabled(bool(record and record.restorable))
        if record:
            self.detail.setText("\n".join(record.messages[:3]) if record.messages else f"操作编号 {record.operation_id}")
            self.detail.setToolTip("\n".join(record.messages))

    def _restore(self):
        index = self.view.currentIndex()
        if index.isValid() and self.records[index.row()].restorable:
            self.result_id = self.records[index.row()].operation_id
            self.accept()


class PreviewDialog(QDialog):
    def __init__(self, parent, plan):
        super().__init__(parent)
        self.setWindowTitle("AI 标注写入预览")
        self.resize(795, 520)
        self.inplace = False
        layout = column(self, margins=(16, 14, 16, 12), spacing=10)
        layout.addWidget(text_label(plan_caption(plan), "section", wrap=True))
        view, model = table(("图片", "原框数", "新框数", "变更"))
        model.set_rows(preview_rows(plan))
        layout.addWidget(view, 1)
        action = row()
        action.addStretch()
        action.addWidget(button("取消", self.reject))
        action.addWidget(button("就地应用…", self._apply_inplace, "danger"))
        action.addWidget(button("导出副本…", self.accept, "primary"))
        layout.addLayout(action)

    def _apply_inplace(self):
        self.inplace = True
        self.accept()


class MainWindow(QMainWindow):
    def __init__(self, state_root=None, *, native_effects=True):
        super().__init__()
        self.setWindowTitle("框镜 BoxLens")
        self.setWindowIcon(brand())
        self.setMinimumSize(900, 640)
        self.resize(1340, 870)
        font = QFont()
        font.setFamilies(["Segoe UI Variable Text", "Microsoft YaHei UI", "Segoe UI"])
        font.setPixelSize(14)
        self.setFont(font)
        self.settings = QSettings("BoxLens", "BoxLens")
        self.preference = self.settings.value("appearance", "system")
        self.state_root = Path(state_root) if state_root else (
            Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation)) / "projects"
        )
        self.project = None
        self.dataset = None
        self.last_location = str(Path.home())
        self.duplicate_scan = False
        self.trusted_checkpoints = set()
        self.compact = None
        self.manual_compact = False
        self.first_show = True
        self.settings_dialog = None
        self.job_title = ""
        self.job_notify = False
        self.job_blocking = True
        self.job_cancelling = False
        self.activity = ActivityDialog(self)
        self.activity.cancel_requested.connect(self._cancel_job)
        self.notifications = DesktopNotifications(self)
        self.jobs = Jobs(self)
        self.jobs.progress.connect(self._progress)
        self.jobs.error.connect(self.report_error)
        self.jobs.cancelled.connect(lambda: self.notice("任务已取消。"))
        self.jobs.busy_changed.connect(self._busy_changed)
        self.jobs.settled.connect(self._job_settled)

        shell = QWidget()
        shell.setObjectName("shell")
        self.setCentralWidget(shell)
        main = column(shell, spacing=0)
        main.addWidget(self._topbar())
        region = row(spacing=0)
        self.stack = QStackedWidget()
        self.pages = {
            "overview": OverviewPage(self), "annotation": AnnotationPage(self.settings), "quality": QualityPage(self),
            "batch": BatchPage(self), "split": SplitPage(self), "ai": AIPage(self),
            "training": TrainingPage(self), "models": ModelCatalogPage(self),
        }
        self.annotation = self.pages["annotation"]
        self.annotation.save_requested.connect(self._save_annotation)
        self.annotation.negative_requested.connect(self._review_negative)
        for page in self.pages.values():
            self.stack.addWidget(page)
        region.addWidget(self._rail())
        region.addWidget(self.stack, 1)
        main.addLayout(region, 1)
        main.addWidget(self._footer())
        self.theme = Theme(self, native_effects)
        self.timer = QTimer(self, interval=2600)
        self.timer.timeout.connect(self._paint_theme)
        self.timer.start()
        self._paint_theme()
        self.apply_annotation_preferences()
        self._layout_rail()
        self.show_page("overview")
        self.open_shortcut = QShortcut(QKeySequence.StandardKey.Open, self)
        self.open_shortcut.activated.connect(self.choose_folder)

    @property
    def busy(self):
        return self.jobs.busy

    def _topbar(self):
        top = QWidget()
        layout = row(top, margins=(14, 9, 18, 8), spacing=10)
        self.rail_toggle = button("", self._toggle_rail, "flat")
        self.rail_toggle.setFixedWidth(44)
        self.rail_toggle.setAccessibleName("切换导航宽度")
        self.rail_toggle.setToolTip("切换导航宽度")
        layout.addWidget(self.rail_toggle)
        mark = QLabel()
        mark.setPixmap(self.windowIcon().pixmap(26, 26))
        layout.addWidget(mark)
        layout.addWidget(text_label("框镜  BoxLens", "brand"))
        self.project_label = text_label("尚未打开项目", "muted")
        self.project_label.setMinimumWidth(60)
        self.project_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.project_label, 1)
        self.open_button = button("打开数据集", role="primary")
        menu = QMenu(self.open_button)
        menu.addAction("打开数据集文件夹…", self.choose_folder)
        menu.addAction("打开 data.yaml…", self.choose_yaml)
        menu.addAction("自定义图片、标签和类别表…", self.choose_paths)
        self.open_button.setMenu(menu)
        layout.addWidget(self.open_button)
        return top

    def _rail(self):
        self.rail = QWidget()
        self.rail.setObjectName("rail")
        layout = column(self.rail, margins=(10, 14, 10, 12), spacing=4)
        names = ("概览", "标注查看", "数据质检", "批量操作", "数据集划分", "AI 标注", "模型训练", "模型库")
        self.nav_group = QButtonGroup(self)
        self.navigation = {}
        for key, name in zip(self.pages, names):
            control = NavButton(key, name, self.rail)
            control.clicked.connect(lambda checked=False, target=key: self.show_page(target))
            self.nav_group.addButton(control)
            self.navigation[key] = control
            layout.addWidget(control)
        layout.addStretch()
        self.settings_button = button("设置", self.show_settings, "nav")
        self.settings_button.setAccessibleName("设置")
        self.settings_button.setToolTip("设置 · 外观、标注、通知和版本")
        layout.addWidget(self.settings_button)
        return self.rail

    def _footer(self):
        footer = QWidget()
        layout = row(footer, margins=(18, 5, 18, 8), spacing=12)
        self.status = text_label("就绪", "caption")
        self.status.setMinimumWidth(100)
        layout.addWidget(self.status, 1)
        self.progress_bar = QProgressBar()
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setFixedWidth(160)
        self.progress_bar.setAccessibleName("任务进度")
        layout.addWidget(self.progress_bar)
        self.progress_bar.hide()
        self.job_count = text_label("", "caption")
        layout.addWidget(self.job_count)
        self.job_count.hide()
        self.cancel_button = button("取消任务", self._cancel_job)
        layout.addWidget(self.cancel_button)
        self.cancel_button.hide()
        self.activity_button = button("任务中心", self.show_activity, "flat")
        layout.addWidget(self.activity_button)
        return footer

    def show_settings(self):
        if self.settings_dialog is None:
            self.settings_dialog = SettingsDialog(self)
        self.settings_dialog.show()
        self.settings_dialog.raise_()
        self.settings_dialog.activateWindow()

    def show_activity(self):
        if self.isMinimized():
            self.showNormal()
        self.activity.show()
        self.activity.raise_()
        self.activity.activateWindow()

    def apply_annotation_preferences(self):
        self.annotation.apply_preferences()
        self.pages["ai"].canvas.apply_settings(self.settings)

    def _set_preference(self, mode):
        self.preference = mode
        self.settings.setValue("appearance", mode)
        self._paint_theme()

    def _paint_theme(self, *, force=False):
        if self.theme.update(self.preference, force=force):
            colors = self.theme.colors
            for key, control in self.navigation.items():
                control.setIcon(icon(key, colors.text))
                control.accent = colors.on_accent if colors.selected == colors.accent else colors.accent
            self.rail_toggle.setIcon(icon("menu", colors.text))
            self.open_button.setIcon(icon("folder", colors.on_accent))
            self.settings_button.setIcon(icon("theme", colors.text))
            self.activity_button.setIcon(icon("history", colors.text))

    def _toggle_rail(self):
        self.manual_compact = not self.compact
        self._layout_rail()

    def _layout_rail(self):
        compact = self.manual_compact or self.width() < 1080
        if compact == self.compact:
            return
        self.compact = compact
        self.rail.setFixedWidth(65 if compact else 192)
        for control in self.navigation.values():
            control.setText("" if compact else control.name)
        self.settings_button.setText("" if compact else "设置")

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "rail"):
            self._layout_rail()
            self._update_project_label()

    def showEvent(self, event):
        super().showEvent(event)
        if self.first_show:
            self.first_show = False
            self._paint_theme(force=True)

    def show_page(self, key):
        if key == "models":
            self.pages[key].sync_repository()
        self.stack.setCurrentWidget(self.pages[key])
        self.navigation[key].setChecked(True)

    def use_model(self, path, purpose):
        if purpose == "training":
            self.pages["training"].set_weights(path)
            self.show_page("training")
        elif purpose == "ai":
            self.pages["ai"].set_model(path)
            self.show_page("ai")

    def notice(self, message):
        self.status.setText(self.status.fontMetrics().elidedText(message, Qt.TextElideMode.ElideRight, max(200, self.status.width())))
        self.status.setToolTip(message)

    def report_error(self, message):
        self.annotation.pending_key = None
        self.notice(message)
        QMessageBox.warning(self, "任务未完成", message)

    def start_job(self, title, work, callback, *, notify=False, blocking=True):
        if self.busy:
            self.notice("另一个任务正在运行。可在任务中心查看进度或取消。")
            return False
        self.job_title = title
        self.job_notify = notify
        self.job_blocking = blocking
        self.job_cancelling = False
        self.activity.start(title)
        return self.jobs.start(work, callback)

    def _busy_changed(self, busy):
        self.stack.setEnabled(not busy or not self.job_blocking)
        self.open_button.setEnabled(not busy)
        self.cancel_button.setVisible(busy)
        self.cancel_button.setEnabled(True)
        self.progress_bar.setVisible(busy)
        self.job_count.setVisible(busy)
        if busy:
            self.progress_bar.setRange(0, 0)
            self.job_count.setText("正在准备")
            self.notice(f"{self.job_title}  ·  正在准备")

    def _progress(self, done, total, message):
        if self.job_cancelling:
            return
        self.activity.update_progress(done, total, message)
        self.progress_bar.setRange(0, max(0, total))
        self.progress_bar.setValue(min(total, max(0, done)))
        self.job_count.setText(progress_count(done, total))
        self.notice(f"{self.job_title}  ·  {message}")

    def _job_settled(self, status, value):
        if status == "success" and isinstance(value, Exception):
            status = "cancelled" if isinstance(value, Cancelled) else "error"
        detail = RESULT_NAMES[status]
        if status != "success":
            detail = str(value) or detail
        elif isinstance(value, OperationResult):
            detail = f"已处理 {value.applied:,} 项 · 失败 {value.failed:,} 项 · 未处理 {value.pending:,} 项"
            if value.failed or value.pending:
                status = "partial"
        elif isinstance(value, Path):
            detail = str(value)
        elif isinstance(value, TrainingResult):
            detail = f"已完成 {value.epochs_completed:,} 轮 · {value.directory}"
        self.activity.finish(status, detail)
        self.notice(f"{self.job_title}  ·  {detail}")
        if self.job_notify and status != "cancelled" and self.settings.value("tasks/notifications", True, type=bool):
            self.notifications.show(self.job_title, detail, status)

    def _cancel_job(self):
        self.job_cancelling = True
        self.jobs.cancel()
        self.activity.cancelling()
        self.cancel_button.setEnabled(False)
        self.notice("正在取消任务…")

    def choose_folder(self):
        if not self.busy:
            value = QFileDialog.getExistingDirectory(self, "打开 YOLO 数据集文件夹", self.last_location)
            if value:
                self.open_path(Path(value))

    def choose_yaml(self):
        if not self.busy:
            value, _ = QFileDialog.getOpenFileName(self, "打开数据配置", self.last_location, "YOLO 数据配置 (*.yaml *.yml)")
            if value:
                self.open_path(Path(value))

    def choose_paths(self):
        if not self.busy:
            dialog = PathsDialog(self, self.last_location)
            if dialog.exec() == QDialog.DialogCode.Accepted:
                self._open_project(dialog.project())

    def open_path(self, path):
        self._open_project(Project(Path(path)))

    def _open_project(self, project):
        if self.busy or not self.annotation.discard_if_confirmed():
            return
        self._scan(project, callback=lambda dataset: self._opened(project, dataset), duplicates=False)

    def _state_dir(self):
        return self.project.state_dir(self.state_root)

    def _scan(self, project, *, callback, duplicates=False, title="扫描数据集"):
        directory = project.state_dir(self.state_root)
        opts = project.scan_options()

        def run(progress, cancelled):
            return scan_dataset(project.source, **opts, negatives=load_negatives(directory),
                                find_duplicates=duplicates, progress=progress, cancelled=cancelled)

        self.start_job(title, run, callback)

    def _opened(self, project, dataset):
        self.project = project
        self.duplicate_scan = False
        self.last_location = str(dataset.root)
        self._set_dataset(dataset)
        self.show_page("overview")
        self.notice(f"已打开 {len(dataset.samples):,} 张图片")

    def _set_dataset(self, dataset, focus_key=None):
        self.dataset = dataset
        for key, page in self.pages.items():
            if key == "annotation":
                page.set_dataset(dataset, focus_key)
            else:
                page.set_dataset(dataset)
        self.setWindowTitle(f"框镜 BoxLens — {dataset.root.name or dataset.source.name}")
        self._update_project_label()

    def _update_project_label(self):
        text = str(self.dataset.source) if self.dataset else "尚未打开项目"
        self.project_label.setText(self.project_label.fontMetrics().elidedText(
            text, Qt.TextElideMode.ElideMiddle, max(80, self.project_label.width())
        ))
        self.project_label.setToolTip(text)

    def rescan(self, *, duplicates=None):
        if self.project is None or self.busy or not self.annotation.discard_if_confirmed():
            return
        if duplicates is not None:
            self.duplicate_scan = duplicates
        self._refresh("已更新质检结果。")

    def _refresh(self, message, focus_key=None):
        self._scan(self.project, callback=lambda dataset: self._updated(dataset, message, focus_key),
                   duplicates=self.duplicate_scan)

    def _updated(self, dataset, message, focus_key=None):
        self._set_dataset(dataset, focus_key)
        self.notice(message)

    def show_issue(self, issue):
        if issue.sample_key and self.annotation.focus_sample(issue.sample_key, issue.line):
            self.show_page("annotation")

    def _save_annotation(self, sample, boxes, resolve_invalid):
        dataset, directory = self.dataset, self._state_dir()
        focus = self.annotation.pending_key or sample.key

        def run(progress, cancelled):
            plan = plan_edit(dataset, sample, boxes, resolve_invalid=resolve_invalid)
            if plan.skipped:
                raise ValueError(plan.skipped[0][1])
            result = write_in_place(plan, directory, progress=progress, cancelled=cancelled)
            if result.failed or result.pending:
                raise ValueError(result.messages[0] if result.messages else "标注写入未完成。")
            negatives = load_negatives(directory)
            if result.applied and boxes and negatives.pop(sample.key, None) is not None:
                save_negatives(directory, negatives)
            return refresh_sample_label(dataset, sample, negatives.get(sample.key))

        self.start_job("保存标注", run, lambda updated: self._updated(updated, "标注已保存。", focus))

    def _review_negative(self, sample, confirm):
        dataset, directory = self.dataset, self._state_dir()

        def run(progress, cancelled):
            if image_signature(sample.image_path) != sample.image_signature:
                raise ValueError("图片在扫描后发生变化。请重新扫描后再确认。")
            if confirm and file_digest(sample.label_path) != sample.label_digest:
                raise ValueError("标签在扫描后发生变化。请重新扫描后再确认。")
            negatives = load_negatives(directory)
            if confirm:
                negatives[sample.key] = sample.image_signature
            else:
                negatives.pop(sample.key, None)
            save_negatives(directory, negatives)
            return refresh_sample_label(dataset, sample, negatives.get(sample.key))

        note = "已确认为负样本。" if confirm else "已取消负样本确认。"
        self.start_job("更新复核状态", run, lambda updated: self._updated(updated, note, sample.key))

    def _choose_destination(self, suffix):
        root = self.dataset.root
        initial = str(root.parent / (root.name + suffix))
        value, _ = QFileDialog.getSaveFileName(
            self, "指定一个新的输出目录", initial, "目录名 (*)",
            options=QFileDialog.Option.DontConfirmOverwrite,
        )
        return Path(value) if value else None

    def save_split(self, plan):
        if self.annotation.dirty:
            self.report_error("请先保存或放弃标注页尚未保存的修改。")
            return
        target = self._choose_destination("_split")
        if target is not None:
            dataset = self.dataset
            self.start_job("导出数据集", lambda progress, cancelled:
                           export_dataset(dataset, plan.entries, target, progress=progress, cancelled=cancelled),
                           self._split_exported, notify=True)

    def _split_exported(self, path):
        self.notice(f"已导出到 {path}")
        dialog = QMessageBox(QMessageBox.Icon.Information, "划分完成", f"已保存到\n{path}", parent=self)
        train = dialog.addButton("用于训练", QMessageBox.ButtonRole.ActionRole)
        dialog.addButton("关闭", QMessageBox.ButtonRole.RejectRole)
        dialog.exec()
        if dialog.clickedButton() == train:
            self.pages["training"].set_data_yaml(path / "data.yaml")
            self.show_page("training")

    def apply_batch(self, plan, *, inplace):
        if self.annotation.dirty:
            self.report_error("请先保存或放弃标注页尚未保存的修改。")
            return
        if not inplace:
            target = self._choose_destination("_edited")
            if target is not None:
                dataset = self.dataset
                self.start_job("导出修改后的副本", lambda progress, cancelled:
                               export_batch(dataset, plan, target, progress=progress, cancelled=cancelled),
                               self._exported, notify=True)
            return
        question = QMessageBox.question(
            self, "确认就地写入", f"将备份并修改 {len(plan.changes):,} 张图片对应的原始标签。继续？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Cancel,
        )
        if question != QMessageBox.StandardButton.Yes:
            return
        directory = self._state_dir()
        self.start_job("应用批量标注修改", lambda progress, cancelled:
                       write_in_place(plan, directory, progress=progress, cancelled=cancelled),
                       self._write_finished, notify=True)

    def _write_finished(self, result):
        outcome = f"已处理 {result.applied:,} 项 · 失败 {result.failed:,} 项 · 未处理 {result.pending:,} 项"
        if result.messages:
            QMessageBox.information(self, "操作结果", outcome + "\n\n" + "\n".join(result.messages[:5]))
        self._refresh(outcome)

    def _exported(self, path):
        self.notice(f"已导出到 {path}")
        QMessageBox.information(self, "导出完成", f"已保存到\n{path}")

    @staticmethod
    def action_name(action):
        from .pages import ACTIONS

        return dict(ACTIONS).get(action, {"edit": "手工标注", "ai": "AI 标注"}.get(action, action))

    def show_history(self):
        if self.project and not self.busy:
            state = self._state_dir()
            self.start_job("读取操作历史", lambda progress, cancelled: history(state), self._history_dialog)
        elif not self.project:
            self.notice("打开数据集后可查看操作历史。")

    def _history_dialog(self, records):
        dialog = HistoryDialog(self, records)
        if dialog.exec() != QDialog.DialogCode.Accepted or self.annotation.dirty:
            if dialog.result_id and self.annotation.dirty:
                self.report_error("请先保存或放弃标注页尚未保存的修改。")
            return
        answer = QMessageBox.question(
            self, "恢复标签", "恢复会检查标签当前内容，并跳过已被其他操作修改的文件。继续？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Cancel,
        )
        if answer == QMessageBox.StandardButton.Yes:
            state = self._state_dir()
            self.start_job("恢复原标签", lambda progress, cancelled:
                           restore_operation(state, dialog.result_id, progress=progress, cancelled=cancelled),
                           self._write_finished)

    def confirm_checkpoint(self, path):
        path = Path(path).absolute()
        try:
            key = (path, image_signature(path))
        except OSError as exc:
            self.report_error(f"无法读取模型：{exc}")
            return False
        if key in self.trusted_checkpoints:
            return True
        confirm = QMessageBox.question(
            self, "确认模型来源",
            f"{path.name}\n\nPyTorch .pt 文件加载时可能执行模型内的代码。请确认这是你自己训练或来自可信来源的模型。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Cancel,
        )
        if confirm == QMessageBox.StandardButton.Yes:
            self.trusted_checkpoints.add(key)
            return True
        return False

    def show_prediction_preview(self, plan):
        if not plan.changes:
            self.notice("当前候选框没有可写入的标签。请检查类别映射、现有标签和选择范围。")
            return
        dialog = PreviewDialog(self, plan)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.apply_batch(plan, inplace=dialog.inplace)

    def closeEvent(self, event):
        if self.busy:
            self.notice("请等待任务完成，或先取消任务。")
            event.ignore()
        elif self.annotation.discard_if_confirmed():
            super().closeEvent(event)
        else:
            event.ignore()
