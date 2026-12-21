"""Appearance, annotation, notifications, model repository and updates."""

from PyQt6.QtWidgets import QComboBox, QFormLayout, QLineEdit, QScrollArea, QWidget

from ..github import parse_repository
from .annotation_preferences import AnnotationPreferences
from .common import Page, button, card, checkbox, column, row, text_label
from .github import UpdatesPanel
from .motion import MotionTabs


class SettingsPage(Page):
    def __init__(self, host):
        super().__init__("设置")
        self.host = host
        tabs = self.tabs = MotionTabs(motion_enabled=host.motion_enabled)
        tabs.addTab(self._general(), "常规")
        tabs.addTab(self._scroll(AnnotationPreferences(host.settings, self._annotation_changed)), "标注与快捷键")
        tabs.addTab(UpdatesPanel(host), "关于与更新")
        self.body.addWidget(tabs, 1)

    @staticmethod
    def _scroll(content):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setWidget(content)
        return scroll

    def _general(self):
        content = QWidget()
        layout = column(content, margins=(12, 12, 12, 12), spacing=12)
        workspace = card()
        form = QFormLayout(workspace)
        form.setContentsMargins(14, 10, 14, 12)
        form.addRow(text_label("工作区", "section"))
        mode = QComboBox()
        for label, key in (("跟随 Windows", "system"), ("浅色", "light"), ("深色", "dark")):
            mode.addItem(label, key)
        mode.setCurrentIndex(mode.findData(self.host.settings["appearance"]))
        mode.currentIndexChanged.connect(lambda: self._appearance_changed(mode))
        form.addRow("主题", mode)
        motion = QComboBox()
        for label, key in (("跟随 Windows", "system"), ("完整动效", "full"), ("减少动效", "reduced")):
            motion.addItem(label, key)
        motion.setCurrentIndex(motion.findData(self.host.settings["motion"]))
        motion.currentIndexChanged.connect(lambda: self._motion_changed(motion.currentData()))
        form.addRow("界面动效", motion)
        form.addRow("面板位置", button("恢复默认布局", self._restore_layouts))
        layout.addWidget(workspace)

        notifications = card()
        notification_layout = column(notifications, margins=(14, 10, 14, 12))
        notification_layout.addWidget(text_label("任务通知", "section"))
        enabled = checkbox("后台任务完成或失败时发送系统通知", self.host.settings["notifications"])
        enabled.toggled.connect(self._notification_changed)
        notification_layout.addWidget(enabled)
        layout.addWidget(notifications)

        repository = card()
        repository_layout = column(repository, margins=(14, 10, 14, 12))
        repository_layout.addWidget(text_label("模型仓库", "section"))
        location = QLineEdit(self.host.settings.get("model_repository", ""))
        location.setPlaceholderText("用户名/仓库名或 GitHub 仓库网址")
        location.returnPressed.connect(lambda: self._save_repository(location))
        actions = row()
        actions.addWidget(location, 1)
        actions.addWidget(button("保存", lambda: self._save_repository(location)))
        repository_layout.addLayout(actions)
        layout.addWidget(repository)
        layout.addStretch()
        return self._scroll(content)

    def _appearance_changed(self, control):
        self.host.settings["appearance"] = control.currentData()
        self.host.save_settings()
        self.host.apply_appearance(origin=control)

    def _motion_changed(self, motion):
        self.host.settings["motion"] = motion
        self.host.save_settings()

    def _notification_changed(self, enabled):
        self.host.settings["notifications"] = enabled
        self.host.save_settings()

    def _restore_layouts(self):
        for page in self.host.pages.values():
            if hasattr(page, "reset_layout"):
                page.reset_layout()

    def _save_repository(self, location):
        value = location.text().strip()
        try:
            name = parse_repository(value) if value else ""
        except ValueError as error:
            self.host.report_error(str(error))
            return
        self.host.settings["model_repository"] = name
        self.host.save_settings()
        self.host.pages["models"].sync_repository()
        location.setText(name)
        self.host.notice("已保存模型仓库。")

    def _annotation_changed(self):
        self.host.save_settings()
        self.host.apply_preferences()
        self.host.notice("已应用标注设置。")
