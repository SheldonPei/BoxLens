"""The shared entry point for appearance, annotation, notifications and releases."""

from PySide6.QtWidgets import QComboBox, QDialog, QLineEdit, QTabWidget, QWidget

from ..github import parse_repository
from .activity import DesktopNotifications
from .annotation_preferences import AnnotationPreferences
from .common import button, card, checkbox, column, row, text_label
from .github import UpdatesPanel


class SettingsDialog(QDialog):
    def __init__(self, host):
        super().__init__(host)
        self.host = host
        self.setWindowTitle("设置 · 框镜")
        self.resize(780, 620)
        layout = column(self, margins=(20, 16, 20, 16), spacing=12)
        layout.addWidget(text_label("设置", "title"))
        tabs = QTabWidget()
        tabs.addTab(self._general(), "常规")
        tabs.addTab(AnnotationPreferences(host.settings, host.apply_annotation_preferences), "标注与快捷键")
        tabs.addTab(UpdatesPanel(host), "关于与更新")
        layout.addWidget(tabs, 1)
        footer = row()
        footer.addStretch()
        footer.addWidget(button("关闭", self.close))
        layout.addLayout(footer)

    def _general(self):
        host = self.host
        page = QWidget()
        layout = column(page, margins=(14, 14, 14, 14), spacing=12)
        appearance = card()
        inside = column(appearance, margins=(15, 12, 15, 12))
        inside.addWidget(text_label("外观", "section"))
        theme = QComboBox()
        theme.setAccessibleName("应用主题")
        for name, mode in (("跟随 Windows", "system"), ("浅色", "light"), ("深色", "dark")):
            theme.addItem(name, mode)
        theme.setCurrentIndex(max(0, theme.findData(host.preference)))
        theme.currentIndexChanged.connect(lambda: host._set_preference(theme.currentData()))
        theme_line = row()
        theme_line.addWidget(text_label("主题"))
        theme_line.addStretch()
        theme_line.addWidget(theme)
        inside.addLayout(theme_line)
        restore = row()
        restore.addWidget(text_label("恢复标注工作区的默认面板位置", "muted", wrap=True), 1)
        restore.addWidget(button("恢复默认布局", host.annotation.reset_layout))
        inside.addLayout(restore)
        layout.addWidget(appearance)

        notification = card()
        content = column(notification, margins=(15, 12, 15, 12))
        content.addWidget(text_label("通知", "section"))
        enabled = checkbox("后台任务完成或失败时发送系统通知",
                           host.settings.value("tasks/notifications", True, type=bool))
        enabled.toggled.connect(lambda value: host.settings.setValue("tasks/notifications", value))
        content.addWidget(enabled)
        state = "Windows 的通知设置可控制提醒是否显示。" if DesktopNotifications.available() else "当前会话无法发送系统托盘通知。任务结果仍会显示在任务中心。"
        content.addWidget(text_label(state, "muted", wrap=True))
        layout.addWidget(notification)
        downloads = card()
        content = column(downloads, margins=(15, 12, 15, 12))
        content.addWidget(text_label("模型下载", "section"))
        repository = QLineEdit(str(host.settings.value("github/modelRepository", "")))
        repository.setAccessibleName("公开模型仓库")
        repository.setPlaceholderText("例如 SheldonPei/BoxLens-Models")
        message = text_label("在模型库中读取此仓库的 Release 附件。", "muted", wrap=True)

        def save_repository():
            value = repository.text().strip()
            try:
                name = parse_repository(value) if value else ""
            except ValueError as error:
                message.setText(str(error))
                return
            host.settings.setValue("github/modelRepository", name)
            repository.setText(name)
            host.pages["models"].sync_repository()
            message.setText("已保存模型仓库。" if name else "已清除模型仓库。")

        repo_line = row()
        repo_line.addWidget(repository, 1)
        repo_line.addWidget(button("保存仓库", save_repository))
        content.addLayout(repo_line)
        content.addWidget(message)
        layout.addWidget(downloads)
        layout.addStretch()
        return page
