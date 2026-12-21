"""BoxLens main window and dataset workflow coordination."""

from __future__ import annotations

from importlib.resources import files
import json
import os
from pathlib import Path
import sys

from PyQt6.QtCore import QEvent, QPoint, QRect, QSize, Qt, QTimer, QUrl
from PyQt6.QtGui import QDesktopServices, QFont, QKeySequence, QPixmap, QShortcut
from PyQt6.QtWidgets import (
    QApplication, QButtonGroup, QDialog, QDialogButtonBox, QFileDialog, QFrame, QGridLayout,
    QInputDialog, QLabel, QLineEdit, QMainWindow, QMessageBox, QPlainTextEdit,
    QSizePolicy, QWidget,
)

from ..data import Cancelled, file_digest, image_signature, refresh_sample_label, scan_dataset
from ..github import DEFAULT_UPDATE_REPOSITORY
from ..operations import OperationResult, export_batch, history, plan_edit, restore_operation, write_in_place
from ..split import create_dataset, export_dataset
from ..state import Project, load_negatives, save_negatives
from ..training import TrainingResult
from ..video import FrameExport
from .activity import ActivityPage, DesktopNotifications, RESULT_NAMES, progress_count
from .ai import AIPage
from .annotation import AnnotationPage
from .common import Jobs, button, column, row, table, text_label
from .evaluation import EvaluationPage, EvaluationSession
from .github import ModelCatalogPage
from .motion import AnimatedStack, SmoothProgress, Snapshot, animation, system_motion_enabled
from .overlays import CommandPalette, ToastStack, WorkspaceGuide, fade_in
from .pages import BatchPage, OverviewPage, QualityPage, SplitPage, operation_name, plan_caption, preview_rows
from .recognition import RecognitionPage, RecognitionRun
from .settings import SettingsPage
from .theme import Theme, brand, icon
from .training import TrainingPage
from .video import VideoPage


NAVIGATION = (
    ("数据集", (
        ("overview", "项目概览", OverviewPage), ("video", "视频截帧", VideoPage),
        ("annotation", "手工标注", AnnotationPage), ("quality", "数据质检", QualityPage),
        ("batch", "批量操作", BatchPage), ("split", "数据集划分", SplitPage),
    )),
    ("模型", (
        ("ai", "AI 标注", AIPage), ("recognition", "模型识别", RecognitionPage),
        ("training", "模型训练", TrainingPage), ("evaluation", "测试集评估", EvaluationPage),
        ("models", "模型库", ModelCatalogPage),
    )),
)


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
            record.timestamp, operation_name(record.action), record.applied, record.failed, record.pending,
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
        self.setMinimumSize(1010, 650)
        screen = self.screen().availableGeometry()
        self.resize(min(1320, screen.width() - 40), min(850, screen.height() - 45))
        font = QFont()
        font.setFamilies(["Segoe UI Variable Text", "Microsoft YaHei UI", "Segoe UI"])
        font.setPixelSize(14)
        self.setFont(font)

        self.state_root = (Path(state_root) if state_root else
                           Path(os.getenv("LOCALAPPDATA") or Path.home()) / "BoxLens" / "BoxLens")
        self.settings_path = self.state_root / "settings.json"
        self.settings = self._load_settings()
        self.dataset = self.project = None
        self._only_split = self._evaluation_origin = None
        self.duplicates = False
        self.last_location = str(Path.home())
        self.trusted_checkpoints = set()
        self.active_page = None
        self._last_status = "就绪"
        self._job_title = ""
        self._job_cancelling = False
        self._job_blocking = False
        self._job_notify = False
        self._system_motion = system_motion_enabled()
        self.theme_transition = None
        self.rail_transition = None
        self.rail_progress = None
        self.rail_layout_timer = QTimer(self, interval=0, singleShot=True)
        self.rail_layout_timer.timeout.connect(lambda: self._move_rail_indicator(animated=False))

        self.notifications = DesktopNotifications(self)
        self.jobs = Jobs(self)
        self.jobs.progress.connect(self._progress)
        self.jobs.error.connect(self.report_error)
        self.jobs.busy_changed.connect(self._busy_changed)
        self.jobs.settled.connect(self._job_settled)

        self._build()
        self.theme = Theme(self, native_effects)
        self.theme_timer = QTimer(self, interval=1500)
        self.theme_timer.timeout.connect(self._refresh_system_appearance)
        self.theme_timer.start()
        self.apply_appearance()
        self.show_page("overview")
        self.open_shortcut = QShortcut(QKeySequence.StandardKey.Open, self)
        self.open_shortcut.activated.connect(self.choose_folder)
        self.command_shortcut = QShortcut(QKeySequence("Ctrl+K"), self)
        self.command_shortcut.activated.connect(self.toggle_commands)
        self.rail_shortcut = QShortcut(QKeySequence("Ctrl+B"), self)
        self.rail_shortcut.activated.connect(self.toggle_rail)
        QApplication.instance().installEventFilter(self)

    def _load_settings(self):
        default = {
            "appearance": "system", "notifications": True, "crosshair": True, "line_width": 2.0,
            "label_size": 13, "label_foreground": "#ffffff", "label_background": "#20252d",
            "label_opacity": 85, "shortcuts": {}, "motion": "system", "compact_navigation": False,
        }
        try:
            loaded = json.loads(self.settings_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            loaded = self._legacy_settings()
        except (OSError, ValueError):
            loaded = {}
        if isinstance(loaded, dict):
            default.update(loaded)
        if default["appearance"] not in {"system", "light", "dark"}:
            default["appearance"] = "system"
        if default["motion"] not in {"system", "full", "reduced"}:
            default["motion"] = "system"
        return default

    def _legacy_settings(self):
        if sys.platform != "win32":
            return {}
        import winreg

        root = r"Software\BoxLens\BoxLens"

        def read(path, name):
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, root + path) as key:
                    value, _ = winreg.QueryValueEx(key, name)
                    return value
            except OSError:
                return None

        preferences = {}
        targets = {
            "appearance": ("", "appearance"), "notifications": (r"\tasks", "notifications"),
            "crosshair": (r"\annotation\style", "crosshair"),
            "line_width": (r"\annotation\style", "line_width"),
            "label_size": (r"\annotation\style", "label_size"),
            "label_opacity": (r"\annotation\style", "opacity"),
            "label_foreground": (r"\annotation\style", "text_color"),
            "label_background": (r"\annotation\style", "background"),
            "model_repository": (r"\github", "modelRepository"),
            "model_directory": (r"\github", "modelDirectory"),
            "update_repository": (r"\github", "updateRepository"),
            "include_prereleases": (r"\github", "includePrereleases"),
        }
        for target, location in targets.items():
            value = read(*location)
            if value is None:
                continue
            try:
                if target in {"crosshair", "notifications", "include_prereleases"}:
                    value = str(value).lower() in {"true", "1"}
                elif target == "line_width":
                    value = float(value)
                elif target in {"label_opacity", "label_size"}:
                    value = int(value)
            except (TypeError, ValueError):
                continue
            preferences[target] = value
        from .annotation_preferences import SHORTCUTS

        preferences["shortcuts"] = {name: value for name in SHORTCUTS
                                    if isinstance(value := read(r"\annotation\shortcuts", name), str)}
        return preferences

    def save_settings(self):
        self.state_root.mkdir(parents=True, exist_ok=True)
        temp = self.settings_path.with_suffix(".tmp")
        temp.write_text(json.dumps(self.settings, ensure_ascii=False, indent=2), encoding="utf-8")
        temp.replace(self.settings_path)

    def _build(self):
        shell = QWidget()
        shell.setObjectName("shell")
        self.setCentralWidget(shell)
        layout = row(shell, spacing=0)
        layout.addWidget(self._build_navigation())
        main = column(spacing=0)
        main.addWidget(self._topbar())
        self.stack = AnimatedStack(motion_enabled=lambda: self.motion_enabled() and not self.busy)
        self.pages = {key: constructor(self) for _, routes in NAVIGATION for key, _, constructor in routes}
        self.annotation = self.pages["annotation"]
        self.activity = ActivityPage(self.motion_enabled)
        self.activity.cancel_requested.connect(self.cancel_job)
        self.pages.update(settings=SettingsPage(self), activity=self.activity)
        for page in self.pages.values():
            # Pages keep their state in the stack. Their individual layouts control scrolling.
            page.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
            self.stack.addWidget(page)
        main.addWidget(self.stack, 1)
        main.addWidget(self._footer())
        layout.addLayout(main, 1)
        self.sponsor_panel = None
        self.commands = CommandPalette(self, self._command_entries())
        self.guide = WorkspaceGuide(self)
        self.toasts = ToastStack(self)
        self._set_rail_width(60 if self.settings["compact_navigation"] else 190)

    def _build_navigation(self):
        rail = self.rail = QWidget()
        rail.setObjectName("rail")
        rail.setFixedWidth(190)
        layout = column(rail, margins=(12, 14, 12, 12), spacing=1)
        title = row(margins=(5, 0, 0, 8))
        mark = QLabel()
        mark.setPixmap(self.windowIcon().pixmap(31, 31))
        title.addWidget(mark)
        self.brand_name = text_label("框镜 BoxLens", "brand")
        title.addWidget(self.brand_name, 1)
        layout.addLayout(title)

        self.navigation = {}
        self.nav_group = QButtonGroup(self)
        self.rail_headings = []
        for group, routes in NAVIGATION:
            heading = row(margins=(13, 4, 0, 1))
            caption = text_label(group, "caption")
            heading.addWidget(caption)
            self.rail_headings.append(caption)
            layout.addLayout(heading)
            for key, name, _ in routes:
                layout.addWidget(self._nav_button(key, name))
        layout.addStretch()
        self.sponsor_button = button("支持一下", self.show_sponsor, "nav")
        self.repository_button = button("GitHub 仓库", self.open_repository, "nav")
        self.sponsor_button.setAccessibleName("支持一下")
        self.repository_button.setAccessibleName("GitHub 仓库")
        self.sponsor_button.setToolTip("支持一下")
        self.repository_button.setToolTip("GitHub 仓库")
        layout.addWidget(self.sponsor_button)
        layout.addWidget(self.repository_button)
        layout.addWidget(self._nav_button("settings", "设置"))
        self.rail_indicator = QWidget(rail)
        self.rail_indicator.setObjectName("railIndicator")
        self.rail_indicator.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.rail_indicator.hide()
        return rail

    def _nav_button(self, key, name):
        control = button(name, lambda _checked=False: self.show_page(key), "nav")
        control.setAccessibleName(name)
        control.setToolTip(name)
        control.setCheckable(True)
        control.setIconSize(QSize(17, 17))
        self.nav_group.addButton(control)
        self.navigation[key] = control
        return control

    def _topbar(self):
        top = QWidget()
        top.setObjectName("topbar")
        layout = row(top, margins=(18, 9, 18, 9), spacing=8)
        self.rail_button = button("", self.toggle_rail, "flat")
        self.rail_button.setFixedWidth(30)
        self.rail_button.setAccessibleName("展开或收起侧栏")
        self.rail_button.setToolTip("展开或收起侧栏 · Ctrl+B")
        layout.addWidget(self.rail_button)
        layout.addWidget(text_label("当前数据集", "caption"))
        self.project_label = text_label("未打开")
        self.project_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        layout.addWidget(self.project_label, 1)
        self.activity_button = self._nav_button("activity", "任务中心")
        self.activity_button.setProperty("role", "flat")
        self.command_button = button("Ctrl+K", self.toggle_commands, "key")
        self.command_button.setAccessibleName("打开命令面板")
        self.opener = button("打开文件夹…", self.choose_folder, "primary")
        self.yaml_opener = button("打开 YAML…", self.choose_yaml)
        self.paths_opener = button("自定义路径…", self.choose_paths, "flat")
        self.create_button = button("新建…", self.choose_new_dataset)
        for control in (self.command_button, self.activity_button, self.opener, self.yaml_opener, self.paths_opener, self.create_button):
            layout.addWidget(control)
        return top

    def _footer(self):
        footer = QWidget()
        footer.setObjectName("footer")
        layout = row(footer, margins=(18, 4, 18, 5), spacing=9)
        self.status = text_label("就绪", "caption")
        self.status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        layout.addWidget(self.status, 1)
        self.progress_bar = SmoothProgress(motion_enabled=self.motion_enabled)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setFixedWidth(130)
        self.progress_bar.setAccessibleName("任务进度")
        self.job_count = text_label("", "caption")
        self.cancel_button = button("取消任务", self.cancel_job, "flat")
        for control in (self.progress_bar, self.job_count, self.cancel_button):
            layout.addWidget(control)
            control.hide()
        return footer

    @property
    def busy(self):
        return self.jobs.busy

    def show_page(self, key):
        if self._evaluation_origin and self.active_page == "annotation" and key != "annotation":
            self.navigation["annotation"].setChecked(True)
            self.return_to_evaluation(page=key)
            return
        self.hide_sponsor()
        self.commands.dismiss(False)
        self.guide.dismiss()
        if key == "models":
            self.pages[key].sync_repository()
        self.active_page = key
        self.navigation[key].setChecked(True)
        self.stack.setCurrentWidget(self.pages[key])
        self._move_rail_indicator()

    def show_settings(self):
        self.show_page("settings")

    def show_activity(self):
        if self.isMinimized():
            self.showNormal()
        self.show_page("activity")

    def motion_enabled(self):
        choice = self.settings["motion"]
        return not getattr(getattr(self, "theme", None), "high_contrast", False) and (
            choice == "full" or choice == "system" and self._system_motion
        )

    def _refresh_system_appearance(self):
        self._system_motion = system_motion_enabled()
        self.apply_appearance()

    def apply_appearance(self, *, force=False, origin=None):
        self._clear_theme_reveal()
        surface = self.centralWidget()
        previous = surface.grab() if origin is not None and self.motion_enabled() and surface.isVisible() else None
        if self.theme.update(self.settings["appearance"], force=force):
            colors = self.theme.colors
            for key, control in self.navigation.items():
                control.setIcon(icon(key, colors.text))
            self.sponsor_button.setIcon(icon("sponsor", colors.text))
            self.repository_button.setIcon(icon("repository", colors.text))
            self.rail_button.setIcon(icon("menu", colors.muted))
            self.apply_preferences()
            if previous is not None:
                layer = Snapshot(surface, previous, origin=origin.mapTo(surface, origin.rect().center()))
                layer.setGeometry(surface.rect())
                layer.show()
                layer.raise_()
                effect = animation(layer, layer.tick, 320)
                self.theme_transition = layer, effect
                effect.finished.connect(self._clear_theme_reveal)
                effect.start()

    def _clear_theme_reveal(self):
        if getattr(self, "theme_transition", None) is not None:
            layer, effect = self.theme_transition
            self.theme_transition = None
            effect.stop()
            layer.hide()
            layer.deleteLater()

    def _command_entries(self):
        entries = [
            (group, label, key, lambda target=key: self.show_page(target), lambda: True)
            for group, routes in NAVIGATION for key, label, _ in routes
        ]
        entries.extend((
            ("工作区", "设置", "settings", self.show_settings, lambda: True),
            ("工作区", "任务中心", "activity tasks", self.show_activity, lambda: True),
            ("数据集", "打开文件夹", "folder Ctrl+O", self.choose_folder, lambda: not self.busy),
            ("数据集", "打开 YAML", "open data yaml", self.choose_yaml, lambda: not self.busy),
            ("数据集", "自定义路径", "paths", self.choose_paths, lambda: not self.busy),
            ("数据集", "新建数据集", "create", self.choose_new_dataset, lambda: not self.busy),
            ("工作区", "检测环境", "cuda gpu", self._check_environment, lambda: not self.busy),
            ("工作区", "展开或收起侧栏", "sidebar Ctrl+B", self.toggle_rail, lambda: True),
            ("工作区", "查看工作区导览", "tour guide", self._start_guide, lambda: True),
        ))
        return tuple(entries)

    def _check_environment(self):
        self.show_page("overview")
        self.pages["overview"].environment.run()

    def _start_guide(self):
        self.hide_sponsor()
        self.guide.start()

    def toggle_commands(self):
        if self.commands.isVisible():
            self.commands.dismiss()
        else:
            self.hide_sponsor()
            self.guide.dismiss()
            self.commands.present()

    def toggle_rail(self):
        self.hide_sponsor()
        compact = not self.settings["compact_navigation"]
        self.settings["compact_navigation"] = compact
        self.save_settings()
        if self.rail_progress is not None:
            self.rail_progress.stop()
            self.rail_progress.deleteLater()
            self.rail_progress = None
        end = 60 if compact else 190
        start = self.rail.width()
        if self.motion_enabled() and self.rail.isVisible():
            self.rail_progress = animation(self, lambda value: self._set_rail_width(round(start + (end - start) * value)))
            self.rail_progress.start()
        else:
            self._set_rail_width(end)

    def _set_rail_width(self, width):
        self.rail.setFixedWidth(width)
        expanded = width >= 156
        self.brand_name.setVisible(expanded)
        for caption in self.rail_headings:
            caption.setVisible(expanded)
        for key, control in self.navigation.items():
            if key != "activity":
                self._set_rail_label(control, expanded)
        for control in (self.sponsor_button, self.repository_button):
            self._set_rail_label(control, expanded)
        self.rail_layout_timer.start()

    @staticmethod
    def _set_rail_label(control, expanded):
        if control.property("compact") != (not expanded):
            control.setProperty("compact", not expanded)
            control.setText(control.accessibleName() if expanded else "")
            control.style().unpolish(control)
            control.style().polish(control)

    def _move_rail_indicator(self, *, animated=True):
        control = self.navigation.get(self.active_page)
        if self.rail_transition is not None:
            self.rail_transition.stop()
            self.rail_transition.deleteLater()
            self.rail_transition = None
        if control is None or control.parentWidget() is not self.rail or not control.isVisible():
            self.rail_indicator.hide()
            return
        y = control.y() + (control.height() - 17) // 2
        target = QRect(control.x() + 3, y, 3, 17)
        start = self.rail_indicator.geometry()
        if animated and self.rail_indicator.isVisible() and self.motion_enabled():
            self.rail_transition = animation(self, lambda amount: self.rail_indicator.move(
                target.x(), round(start.y() + (y - start.y()) * amount)), 160)
            self.rail_transition.start()
        else:
            self.rail_indicator.setGeometry(target)
        self.rail_indicator.show()
        self.rail_indicator.raise_()

    def apply_preferences(self):
        for page in self.pages.values():
            if hasattr(page, "apply_preferences"):
                page.apply_preferences()

    def open_repository(self):
        url = QUrl(f"https://github.com/{DEFAULT_UPDATE_REPOSITORY}")
        if not QDesktopServices.openUrl(url):
            self.report_error("无法打开 BoxLens 仓库，请检查默认浏览器设置。")

    def show_sponsor(self):
        if self.sponsor_panel is not None and self.sponsor_panel.isVisible():
            self.hide_sponsor()
            return
        self.commands.dismiss(False)
        self.guide.dismiss()
        if self.sponsor_panel is None:
            try:
                source = files("boxlens").joinpath("assets", "sponsor.jpg").read_bytes()
            except OSError:
                self.report_error("无法读取赞赏二维码。")
                return
            image = QPixmap()
            if not image.loadFromData(source):
                self.report_error("无法读取赞赏二维码。")
                return
            code = image.copy(280, 136, 600, 600)
            panel = QFrame(self.centralWidget())
            panel.setObjectName("sponsorPanel")
            layout = column(panel, margins=(12, 9, 12, 12), spacing=7)
            heading = row()
            heading.addWidget(text_label("支持一下", "section"), 1)
            dismiss = button("关闭", self.hide_sponsor, "flat")
            heading.addWidget(dismiss)
            layout.addLayout(heading)
            picture = QLabel()
            picture.setAccessibleName("赞赏二维码")
            picture.setPixmap(code.scaled(184, 184, Qt.AspectRatioMode.KeepAspectRatio,
                                          Qt.TransformationMode.SmoothTransformation))
            layout.addWidget(picture, 0, Qt.AlignmentFlag.AlignHCenter)
            self.sponsor_panel = panel
        self.sponsor_panel.adjustSize()
        self._position_sponsor()
        self.sponsor_panel.raise_()
        self.sponsor_panel.show()
        fade_in(self.sponsor_panel, self.motion_enabled())

    def hide_sponsor(self):
        if self.sponsor_panel is not None:
            self.sponsor_panel.hide()

    def _position_sponsor(self):
        panel, shell = self.sponsor_panel, self.centralWidget()
        origin = self.sponsor_button.mapTo(shell, QPoint(self.sponsor_button.width() + 10, 0))
        panel.move(min(origin.x(), shell.width() - panel.width() - 8),
                   max(8, min(origin.y(), shell.height() - panel.height() - 8)))

    def eventFilter(self, widget, event):
        guide = getattr(self, "guide", None)
        if guide is not None and guide.isVisible() and event.type() == QEvent.Type.KeyPress and (
            event.key() == Qt.Key.Key_Escape
        ):
            guide.dismiss()
            return True
        commands = getattr(self, "commands", None)
        if commands is not None and commands.isVisible():
            if event.type() == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Escape:
                commands.dismiss()
                return True
            if event.type() == QEvent.Type.MouseButtonPress and isinstance(widget, QWidget):
                if widget not in (commands, self.command_button) and not commands.isAncestorOf(widget):
                    commands.dismiss(False)
        panel = getattr(self, "sponsor_panel", None)
        if panel is not None and panel.isVisible():
            if event.type() == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Escape:
                self.hide_sponsor()
                return True
            if event.type() == QEvent.Type.MouseButtonPress and isinstance(widget, QWidget):
                if widget not in (panel, self.sponsor_button) and not panel.isAncestorOf(widget):
                    self.hide_sponsor()
        return super().eventFilter(widget, event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._clear_theme_reveal()
        if hasattr(self, "project_label"):
            self._update_project_label()
            self.notice(self._last_status)
        if getattr(self, "sponsor_panel", None) is not None:
            self._position_sponsor()
        if hasattr(self, "toasts"):
            self.commands.reposition()
            self.toasts.reposition()
            self.guide.reposition()
            self.rail_layout_timer.start()

    def showEvent(self, event):
        super().showEvent(event)
        self.apply_appearance(force=True)
        self._move_rail_indicator(animated=False)

    def _update_project_label(self):
        text = self.dataset.root.name if self.dataset else "未打开"
        self.project_label.setText(self.project_label.fontMetrics().elidedText(
            text, Qt.TextElideMode.ElideRight, max(80, self.project_label.width())))
        self.project_label.setToolTip(str(self.dataset.root) if self.dataset else "")

    def notice(self, message):
        self._last_status = str(message)
        self.status.setText(self.status.fontMetrics().elidedText(
            self._last_status, Qt.TextElideMode.ElideRight, max(100, self.status.width())))
        self.status.setToolTip(self._last_status)

    def report_error(self, message):
        self.notice(message)
        QMessageBox.warning(self, "任务未完成", str(message))

    def start_job(self, title, work, done, *, notify=False, blocking=True):
        if self.busy:
            self.notice("另一个任务正在运行。可在任务中心查看进度或取消。")
            return False
        self._job_title, self._job_notify, self._job_blocking = title, notify, blocking
        self._job_cancelling = False
        self.activity.start(title)
        return self.jobs.start(work, done)

    def _busy_changed(self, busy):
        for key, page in self.pages.items():
            if key not in {"activity", "settings"}:
                page.setEnabled(not busy or not self._job_blocking)
        for control in (self.opener, self.yaml_opener, self.paths_opener, self.create_button):
            control.setEnabled(not busy)
        for control in (self.progress_bar, self.job_count, self.cancel_button):
            control.setVisible(busy)
        self.cancel_button.setEnabled(busy)
        if busy:
            self._progress(0, 0, "正在准备")

    def _progress(self, done, total, message):
        if self._job_cancelling:
            return
        self.activity.update_progress(done, total, str(message))
        self.progress_bar.setRange(0, 1000 if total > 0 else 0)
        if total > 0:
            self.progress_bar.setValue(1000 * min(total, max(0, done)) // total)
        self.job_count.setText(progress_count(done, total))
        self.notice(f"{self._job_title}  ·  {message}")

    def _job_settled(self, status, value):
        action = None
        if status == "success" and isinstance(value, Exception):
            status = "cancelled" if isinstance(value, Cancelled) else "error"
        detail = RESULT_NAMES[status]
        if status != "success":
            detail = str(value) or detail
        elif isinstance(value, OperationResult):
            detail = f"已处理 {value.applied:,} 项 · 失败 {value.failed:,} 项 · 未处理 {value.pending:,} 项"
            if value.failed or value.pending:
                status = "partial"
            if self.project and value.restorable and value.action != "restore":
                directory = self._state_dir()
                action = "撤销这次写入", lambda: self._undo_from_toast(directory, value.operation_id)
        elif isinstance(value, (FrameExport, RecognitionRun)):
            status = {name: key for key, name in RESULT_NAMES.items()}.get(value.status, status)
            detail = value.summary
        elif isinstance(value, TrainingResult):
            detail = f"{value.epochs_completed} 轮 · {value.directory}"
        elif isinstance(value, EvaluationSession):
            run = value.runs[0]
            detail = f"{len(value.runs)} 个模型 · 已评估 {len(run.images):,} 张 · 跳过 {len(run.skipped):,} 张"
        elif isinstance(value, Path):
            detail = str(value)
        self.activity.finish(status, detail)
        self.notice(f"{self._job_title}  ·  {detail}")
        if self._job_notify:
            self.toasts.push(f"{self._job_title} · {RESULT_NAMES[status]}", detail, status, action)
        if self._job_notify and status != "cancelled" and self.settings["notifications"]:
            self.notifications.show(f"{self._job_title}：{RESULT_NAMES[status]}", detail, status)

    def _undo_from_toast(self, directory, operation_id):
        if not self.project or self._state_dir() != directory:
            self.notice("切回本次写入所使用的数据集后再撤销。")
            return False
        if self.busy:
            self.notice("请等当前任务完成，再撤销这次写入。")
            return False
        if not self._can_export():
            return False
        return self.start_job("恢复原标签", lambda progress, stop:
                              restore_operation(directory, operation_id, progress=progress, cancelled=stop),
                              self._write_finished, notify=True)

    def cancel_job(self):
        if self.busy:
            self._job_cancelling = True
            self.jobs.cancel()
            self.activity.cancelling()
            self.cancel_button.setEnabled(False)
            self.notice(f"{self._job_title}  ·  正在取消，等待当前步骤结束…")

    def choose_folder(self):
        if self.busy:
            return
        selected = QFileDialog.getExistingDirectory(self, "打开数据集文件夹", self.last_location)
        if selected:
            self.open_path(selected)

    def choose_yaml(self):
        if self.busy:
            return
        selected, _ = QFileDialog.getOpenFileName(self, "打开 YOLO YAML", self.last_location, "YOLO YAML (*.yaml *.yml)")
        if selected:
            self.open_path(selected)

    def choose_paths(self):
        if not self.busy:
            dialog = PathsDialog(self, self.last_location)
            if dialog.exec() == QDialog.DialogCode.Accepted:
                self._open_project(dialog.project())

    def choose_new_dataset(self):
        if self.busy or not self.annotation.discard_if_confirmed():
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("新建 YOLO 数据集")
        dialog.resize(590, 390)
        layout = column(dialog, margins=(18, 16, 18, 14))
        paths = ()
        selected = text_label("未选择图片", "caption")
        categories = QPlainTextEdit()
        categories.setPlaceholderText("每行一个类别名称")

        def choose():
            nonlocal paths
            files_, _ = QFileDialog.getOpenFileNames(dialog, "选择图片", self.last_location,
                                                      "图片 (*.png *.jpg *.jpeg *.bmp)")
            if files_:
                paths = files_
                selected.setText(f"已选择 {len(paths):,} 张图片")

        def submit():
            names = tuple(line.strip() for line in categories.toPlainText().splitlines() if line.strip())
            if not paths or not names:
                QMessageBox.warning(dialog, "新建数据集", "请选择图片并填写至少一个类别。")
                return
            root = Path(self.last_location) / "yolo-dataset"
            destination = self._destination("", root=root, parent=dialog)
            if destination is not None:
                dialog.accept()
                self.start_job("新建数据集", lambda progress, stop:
                               create_dataset(paths, names, destination, progress=progress, cancelled=stop),
                               self.open_path, notify=True)

        inputs = row()
        inputs.addWidget(button("选择图片…", choose))
        inputs.addWidget(selected, 1)
        layout.addLayout(inputs)
        layout.addWidget(text_label("类别名称"))
        layout.addWidget(categories, 1)
        actions = row()
        actions.addStretch()
        actions.addWidget(button("取消", dialog.reject))
        actions.addWidget(button("创建…", submit, "primary"))
        layout.addLayout(actions)
        dialog.exec()

    def open_path(self, path):
        self._open_project(Project(Path(path)))

    def _open_project(self, project, *, focus_path=None, only_split=None):
        if self.busy or not self.annotation.discard_if_confirmed():
            return

        def finish(dataset):
            sample = next((item for item in dataset.samples if item.image_path == focus_path), None)
            if focus_path is not None and sample is None:
                self.notice("当前数据集中找不到评估图片。")
                return
            origin = self._evaluation_origin
            if sample and origin is None and self.project:
                current = self.annotation.current_sample
                origin = (self.project, self._only_split, self.duplicates, self.last_location,
                          current.key if current else None)
            self._evaluation_origin = origin if sample else None
            self.project = project
            self._only_split = only_split
            self.duplicates = False
            self.last_location = str(dataset.root)
            self._set_dataset(dataset, sample.key if sample else None)
            if sample:
                self._show_evaluation_annotation()
                return
            self.show_page("overview")
            self.annotation.return_button.hide()
            self.notice(f"已打开 {len(dataset.samples):,} 张图片")

        self._scan(project, False, finish, only_split=only_split)

    def _scan(self, project, duplicates, finish, *, verify_images=False, only_split=None):
        directory = project.state_dir(self.state_root / "projects")
        self.start_job("扫描数据集", lambda progress, stop:
                       scan_dataset(project.source, **project.scan_options(), negatives=load_negatives(directory),
                                    find_duplicates=duplicates, verify_images=verify_images, only_split=only_split,
                                    progress=progress, cancelled=stop), finish)

    def _state_dir(self):
        return self.project.state_dir(self.state_root / "projects")

    def _set_dataset(self, dataset, focus_key=None):
        self.dataset = dataset
        for key, page in self.pages.items():
            if key == "annotation":
                page.set_dataset(dataset, focus_key)
            elif hasattr(page, "set_dataset"):
                page.set_dataset(dataset)
        self.setWindowTitle(f"框镜 BoxLens — {dataset.root.name}")
        self._update_project_label()

    def rescan(self, *, duplicates=None, verify_images=False):
        if self.project and not self.busy and self.annotation.discard_if_confirmed():
            if duplicates is not None:
                self.duplicates = duplicates
            self._scan(self.project, self.duplicates, self._set_dataset, verify_images=verify_images,
                       only_split=self._only_split)

    def show_issue(self, issue):
        if issue.sample_key and self.annotation.focus_sample(issue.sample_key, issue.line):
            self.show_page("annotation")

    def annotate_evaluation_sample(self, project, sample, classes, *, standalone):
        if self.busy:
            return
        if self.dataset and self.dataset.classes == classes:
            current = next((item for item in self.dataset.samples if item.image_path == sample.image_path
                            and item.label_path == sample.label_path), None)
            if current:
                if self.annotation.focus_sample(current.key):
                    self._show_evaluation_annotation()
                return
        self._open_project(project, focus_path=sample.image_path, only_split=None if standalone else "test")

    def _show_evaluation_annotation(self):
        self.annotation.return_button.show()
        self.show_page("annotation")

    def return_to_evaluation(self, *, page="evaluation"):
        if self.busy or not self.annotation.discard_if_confirmed():
            return

        def finish():
            self.annotation.return_button.hide()
            self.show_page(page)
            if page == "evaluation":
                self.pages["evaluation"].return_from_annotation()

        if self._evaluation_origin is None:
            finish()
            return
        project, only_split, duplicates, location, key = self._evaluation_origin

        def restore(dataset):
            self._evaluation_origin = None
            self.project, self._only_split, self.duplicates, self.last_location = project, only_split, duplicates, location
            self._set_dataset(dataset, key)
            finish()

        self._scan(project, duplicates, restore, only_split=only_split)

    def save_annotation(self, sample, boxes, resolve_invalid=False, *, focus_key=None):
        if not self.project or self.busy:
            return False
        directory, dataset = self._state_dir(), self.dataset

        def work(progress, stop):
            plan = plan_edit(dataset, sample, boxes, resolve_invalid=resolve_invalid)
            if plan.skipped:
                raise ValueError(plan.skipped[0][1])
            if plan.changes:
                result = write_in_place(plan, directory, progress=progress, cancelled=stop)
                if result.failed or result.pending:
                    raise ValueError(result.messages[0] if result.messages else "标注写入未完成。")
            negatives = load_negatives(directory)
            if boxes and negatives.pop(sample.key, None) is not None:
                save_negatives(directory, negatives)
            return refresh_sample_label(dataset, sample, negatives.get(sample.key))

        return self.start_job("保存标注", work, lambda updated: self._set_dataset(updated, focus_key or sample.key))

    def review_negative(self, sample, confirm):
        directory, dataset = self._state_dir(), self.dataset

        def work(progress, stop):
            if image_signature(sample.image_path) != sample.image_signature or (
                confirm and file_digest(sample.label_path) != sample.label_digest
            ):
                raise ValueError("文件在扫描后发生变化。请重新扫描后再确认。")
            negatives = load_negatives(directory)
            if confirm:
                negatives[sample.key] = sample.image_signature
            else:
                negatives.pop(sample.key, None)
            save_negatives(directory, negatives)
            return refresh_sample_label(dataset, sample, negatives.get(sample.key))

        return self.start_job("更新复核状态", work, lambda updated: self._set_dataset(updated, sample.key))

    def _destination(self, suffix, *, root=None, parent=None):
        root = root or self.dataset.root
        parent = parent or self
        folder = QFileDialog.getExistingDirectory(parent, "选择输出目录的上级文件夹", str(root.parent))
        if not folder:
            return None
        value, ok = QInputDialog.getText(parent, "新建输出目录", "输入新目录的名称", text=root.name + suffix)
        name = value.strip()
        if not ok or not name:
            return None
        if name in {".", ".."} or any(char in name for char in r'<>:"/\|?*') or name.endswith("."):
            self.report_error("请输入有效的 Windows 目录名称。")
            return None
        return Path(folder) / name

    def _ask(self, title, message, parent=None):
        yes, no = QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.No
        return QMessageBox.question(parent or self, title, message, yes | no, no) == yes

    def _can_export(self):
        if self.busy or not self.dataset:
            return False
        if self.annotation.dirty:
            self.report_error("请先保存或放弃尚未保存的标注。")
            return False
        return True

    def save_split(self, plan):
        if not plan or not self._can_export():
            return
        destination = self._destination("_split")
        if destination is None:
            return
        data = self.dataset

        def finish(path):
            if self._ask("已导出", f"已保存到\n{path}\n\n是否用这份数据开始训练？"):
                self.pages["training"].set_data_yaml(path / "data.yaml")
                self.show_page("training")

        self.start_job("导出数据集", lambda progress, stop:
                       export_dataset(data, plan.entries, destination, progress=progress, cancelled=stop), finish, notify=True)

    def apply_batch(self, plan, *, inplace):
        if not self._can_export():
            return
        if inplace:
            if not self._ask("确认就地写入", f"将先备份，再修改 {len(plan.changes):,} 张图片的标签。继续？"):
                return
            directory = self._state_dir()
            self.start_job("应用标注修改", lambda progress, stop:
                           write_in_place(plan, directory, progress=progress, cancelled=stop),
                           self._write_finished, notify=True)
        else:
            destination = self._destination("_edited")
            if destination is not None:
                data = self.dataset
                self.start_job("导出标注副本", lambda progress, stop:
                               export_batch(data, plan, destination, progress=progress, cancelled=stop),
                               lambda path: self.notice(f"已保存到 {path}"), notify=True)

    def _write_finished(self, result):
        if result.failed or result.pending:
            detail = f"已处理 {result.applied:,} 项 · 失败 {result.failed:,} 项 · 未处理 {result.pending:,} 项"
            QMessageBox.warning(self, "操作未全部完成", detail + "\n\n" + "\n".join(result.messages[:5]))
        if self.project:
            self._scan(self.project, self.duplicates, self._set_dataset, only_split=self._only_split)

    def show_history(self):
        if not self.project:
            self.notice("打开数据集后可查看操作历史。")
            return
        directory = self._state_dir()
        self.start_job("读取操作历史", lambda _progress, _stop: history(directory), self._history_dialog)

    def _history_dialog(self, records):
        dialog = HistoryDialog(self, records)
        if dialog.exec() == QDialog.DialogCode.Accepted and self._can_export():
            if self._ask("恢复标签", "确定恢复所选操作？外部另行修改过的文件会被跳过。"):
                directory = self._state_dir()
                self.start_job("恢复原标签", lambda progress, stop:
                               restore_operation(directory, dialog.result_id, progress=progress, cancelled=stop),
                               self._write_finished, notify=True)

    def confirm_checkpoint(self, path):
        path = Path(path).absolute()
        try:
            key = path, image_signature(path)
        except OSError as error:
            self.report_error(f"无法读取模型：{error}")
            return False
        if key not in self.trusted_checkpoints:
            if not self._ask("确认模型来源",
                             f"{path.name}\n\n加载 .pt 可能执行检查点内的代码。确认它由你训练或来自可信发布者？"):
                return False
            self.trusted_checkpoints.add(key)
        return True

    def use_model(self, path, purpose, *, data_yaml=None):
        if purpose == "training":
            self.pages["training"].set_weights(path)
            self.show_page("training")
        elif purpose == "ai":
            self.pages["ai"].set_model(path)
            self.show_page("ai")
        elif purpose == "recognition":
            self.show_page("recognition")
            self.pages["recognition"].set_model(path)
        elif purpose == "evaluation":
            page = self.pages["evaluation"]
            if data_yaml is not None:
                page.set_source(data_yaml)
            page.set_model(path)
            self.show_page("evaluation")

    def show_ai_preview(self, plan):
        if not plan.changes:
            self.notice("没有可写入的候选框，请检查类别映射和所选范围。")
            return
        dialog = PreviewDialog(self, plan)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.apply_batch(plan, inplace=dialog.inplace)

    def closeEvent(self, event):
        if self.busy:
            self.notice("请先取消任务或等待任务结束。")
            event.ignore()
        elif not self.annotation.discard_if_confirmed():
            event.ignore()
        else:
            self.hide_sponsor()
            if self.notifications.tray is not None:
                self.notifications.tray.hide()
            super().closeEvent(event)
