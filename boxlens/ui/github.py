"""GitHub update settings and a catalog of user-selected public model releases."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QCheckBox, QFileDialog, QLineEdit, QWidget

from .. import __version__
from ..github import DEFAULT_UPDATE_REPOSITORY, GitHubError, check_update, download_model, list_models, parse_repository
from .common import Page, button, card, column, row, table, text_label


class UpdatesPanel(QWidget):
    def __init__(self, host):
        super().__init__()
        self.host = host
        self.release_url = None
        layout = column(self, margins=(12, 12, 12, 12), spacing=10)
        layout.addWidget(text_label(f"BoxLens 当前版本  {__version__}"))
        layout.addWidget(text_label("更新仓库", "muted"))
        self.repository = QLineEdit(str(host.settings.value("github/updateRepository", DEFAULT_UPDATE_REPOSITORY)))
        self.repository.setAccessibleName("更新仓库")
        self.repository.setPlaceholderText(DEFAULT_UPDATE_REPOSITORY)
        layout.addWidget(self.repository)
        self.preview = QCheckBox("包含预发行版本")
        self.preview.setChecked(host.settings.value("github/includePrereleases", False, type=bool))
        layout.addWidget(self.preview)
        actions = row()
        self.check_button = button("检查更新", self.check, "primary")
        self.open_button = button("打开 Release 下载页", self.open_release)
        actions.addWidget(self.check_button)
        actions.addWidget(self.open_button)
        actions.addStretch()
        layout.addLayout(actions)
        self.status = text_label("", "muted", wrap=True)
        layout.addWidget(self.status)
        layout.addStretch()
        self.repository.textChanged.connect(self._reset)
        self.preview.toggled.connect(self._channel_changed)
        self._reset()

    def _channel_changed(self, checked):
        self.host.settings.setValue("github/includePrereleases", checked)
        self._reset()

    def _reset(self):
        self.release_url = None
        self.open_button.setEnabled(False)
        self.status.setText("")

    def check(self):
        self._reset()
        try:
            repository = parse_repository(self.repository.text() or DEFAULT_UPDATE_REPOSITORY)
        except ValueError as error:
            self.host.report_error(str(error))
            return
        self.repository.setText(repository)
        self.host.settings.setValue("github/updateRepository", repository)
        preview = self.preview.isChecked()

        def work(progress, cancelled):
            try:
                return check_update(repository, include_prereleases=preview, progress=progress, cancelled=cancelled)
            except GitHubError as error:
                return error

        def show(result):
            if self.repository.text() != repository or self.preview.isChecked() != preview:
                return
            if isinstance(result, GitHubError):
                self.status.setText(str(result))
                return
            self.release_url = result.url
            self.open_button.setEnabled(True)
            self.status.setText(f"发现新版本 {result.tag}，可前往 Release 页面下载。" if result.newer
                                else f"当前版本已是最新。此通道的最新 Release 为 {result.tag}。")

        self.host.start_job("检查 GitHub 更新", work, show)

    def open_release(self):
        if self.release_url and not QDesktopServices.openUrl(QUrl(self.release_url)):
            self.host.report_error(f"浏览器无法打开此下载页：{self.release_url}")


class ModelCatalogPage(Page):
    def __init__(self, host):
        super().__init__("模型目录")
        self.host = host
        self.assets = ()
        controls = card()
        form = column(controls, margins=(14, 12, 14, 12))
        form.addWidget(text_label("公开模型仓库", "muted"))
        fields = row()
        self.repository = QLineEdit()
        self.repository.setAccessibleName("GitHub 模型仓库")
        self.repository.setPlaceholderText("用户名/仓库名 或 https://github.com/用户名/仓库名")
        self.fetch_button = button("读取 Releases", self.refresh, "primary")
        fields.addWidget(self.repository, 1)
        fields.addWidget(self.fetch_button)
        form.addLayout(fields)
        form.addWidget(text_label("选择你信任的发布者。PT 模型可用于 AI 标注和训练，ONNX 模型可用于 AI 标注。",
                                  "muted", wrap=True))
        self.body.addWidget(controls)
        self.status = text_label("", "muted", wrap=True)
        self.body.addWidget(self.status)
        self.view, self.model = table(("模型附件", "版本", "大小", "完整性校验"))
        self.body.addWidget(self.view, 1)
        actions = row()
        self.download_button = button("下载到…", self.download, "primary")
        self.ai_button = button("用于 AI 标注", lambda: self.use("ai"))
        self.training_button = button("用于训练", lambda: self.use("training"))
        for control in (self.download_button, self.ai_button, self.training_button):
            actions.addWidget(control)
        actions.addStretch()
        self.body.addLayout(actions)
        self.repository.textChanged.connect(self._clear)
        self.repository.editingFinished.connect(self._save_repository)
        self.view.selectionModel().selectionChanged.connect(self._buttons)
        self.sync_repository()
        self._clear()

    def sync_repository(self):
        value = str(self.host.settings.value("github/modelRepository", ""))
        if value != self.repository.text():
            self.repository.setText(value)

    def set_dataset(self, dataset):
        pass

    def _save_repository(self):
        value = self.repository.text().strip()
        try:
            repository = parse_repository(value) if value else ""
        except ValueError:
            return
        self.host.settings.setValue("github/modelRepository", repository)

    def _clear(self):
        self.assets = ()
        self.model.set_rows(())
        configured = bool(self.repository.text().strip())
        self.fetch_button.setEnabled(configured)
        self.status.setText("点击“读取 Releases”列出此仓库发布的模型。" if configured
                            else "填写公开仓库地址即可浏览其中发布的 .pt 和 .onnx 附件。")
        self._buttons()

    def refresh(self):
        try:
            repository = parse_repository(self.repository.text())
        except ValueError as error:
            self.host.report_error(str(error))
            return
        self.repository.setText(repository)
        self._save_repository()
        self._clear()

        def work(progress, cancelled):
            try:
                return list_models(repository, progress=progress, cancelled=cancelled)
            except GitHubError as error:
                return error

        def show(result):
            if repository != self.repository.text():
                return
            if isinstance(result, GitHubError):
                self.status.setText(str(result))
                return
            self.assets = result
            self.model.set_rows((item.name, item.tag, _size(item.size), "SHA-256" if item.digest else "文件大小")
                                for item in result)
            self.status.setText(f"{repository} · {len(result)} 个模型附件" if result
                                else "此仓库的公开 Releases 中暂无可下载的 PT 或 ONNX 模型附件。")
            if result:
                self.view.selectRow(0)
            self._buttons()

        self.host.start_job("读取 GitHub 模型目录", work, show)

    def _selected(self):
        selected = self.view.selectionModel().selectedRows()
        if selected and 0 <= selected[0].row() < len(self.assets):
            return self.assets[selected[0].row()]
        return None

    def _receipt_key(self, model):
        identity = [model.repository.lower(), model.asset_id, model.updated, model.digest, model.size]
        key = hashlib.sha256(json.dumps(identity).encode()).hexdigest()
        return f"github/modelDownloads/{key}"

    def _local_path(self, item):
        if item is None:
            return None
        saved = self.host.settings.value(self._receipt_key(item), "")
        if saved:
            try:
                name, mtime = json.loads(saved)
                path = Path(name)
                metadata = path.stat()
                if path.is_file() and path.name == item.name and metadata.st_size == item.size and metadata.st_mtime_ns == mtime:
                    return path
            except (ValueError, TypeError, OSError):
                pass
        return None

    def _buttons(self):
        item = self._selected()
        local = self._local_path(item)
        self.download_button.setEnabled(item is not None)
        self.ai_button.setEnabled(local is not None)
        self.training_button.setEnabled(local is not None and local.suffix.lower() == ".pt")
        for control in (self.ai_button, self.training_button):
            control.setToolTip(str(local) if local else "先下载所选模型。")
        if local and local.suffix.lower() == ".onnx":
            self.training_button.setToolTip("训练需要 PT 权重文件。")

    def download(self):
        item = self._selected()
        if item is None:
            return
        last_dir = str(self.host.settings.value("github/modelDirectory", str(Path.home() / "Downloads")))
        folder = QFileDialog.getExistingDirectory(self, "选择模型保存目录", last_dir)
        if not folder:
            return
        self.host.settings.setValue("github/modelDirectory", folder)

        def work(progress, cancelled):
            return download_model(item, folder, progress=progress, cancelled=cancelled)

        def saved(path):
            self.host.settings.setValue(self._receipt_key(item), json.dumps([str(path), path.stat().st_mtime_ns]))
            self._buttons()
            self.status.setText(f"模型已保存到 {path}")
            self.host.notice(f"已下载 {item.name}")

        self.host.start_job("下载模型", work, saved, notify=True, blocking=False)

    def use(self, purpose):
        local = self._local_path(self._selected())
        if local is None:
            self._buttons()
            self.host.report_error("模型文件已移动或发生变化，请重新下载。")
        elif purpose == "ai" or local.suffix.lower() == ".pt":
            self.host.use_model(local, purpose)


def _size(value):
    if value >= 1024 ** 2:
        return f"{value / 1024 ** 2:.1f} MiB"
    if value >= 1024:
        return f"{value / 1024:.1f} KiB"
    return f"{value} B"
