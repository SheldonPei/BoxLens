"""GitHub update settings and a catalog of user-selected public model releases."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from PyQt6.QtCore import QTimer, QUrl
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import QApplication, QButtonGroup, QCheckBox, QFileDialog, QLineEdit, QSizePolicy, QWidget

from .. import __version__
from ..github import DEFAULT_UPDATE_REPOSITORY, GitHubError, check_update, download_model, list_models, parse_repository
from .common import Page, button, card, column, row, table, text_label
from .motion import SmoothProgress


def _status(label, message, role="muted"):
    label.setText(message)
    if label.property("role") != role:
        label.setProperty("role", role)
        label.style().unpolish(label)
        label.style().polish(label)


class _TransferProgress(SmoothProgress):
    def __init__(self, accessible_name, motion_enabled):
        super().__init__(motion_enabled=motion_enabled)
        self.setAccessibleName(accessible_name)
        self.setTextVisible(False)
        self.hide()

    def begin(self):
        self.setRange(0, 0)
        self.show()

    def update_count(self, done, total):
        self.setRange(0, 1000 if total > 0 else 0)
        if total > 0:
            self.setValue(1000 * min(total, max(0, done)) // total)


def _copy_feedback(control, value, caption):
    if value:
        QApplication.clipboard().setText(value)
        control.setText("✓ 已复制")
        timer = getattr(control, "_copy_timer", None)
        if timer is None:
            timer = control._copy_timer = QTimer(control, singleShot=True, interval=1400)
            timer.timeout.connect(lambda: control.setText(caption))
        timer.start()


class UpdatesPanel(QWidget):
    def __init__(self, host):
        super().__init__()
        self.host = host
        self.release_url = None
        self._active_request = None
        layout = column(self, margins=(12, 12, 12, 12), spacing=10)
        layout.addWidget(text_label(f"BoxLens 当前版本  {__version__}"))
        layout.addWidget(text_label("更新仓库", "muted"))
        self.repository = QLineEdit(str(host.settings.get("update_repository", DEFAULT_UPDATE_REPOSITORY)))
        self.repository.setAccessibleName("更新仓库")
        self.repository.setPlaceholderText(DEFAULT_UPDATE_REPOSITORY)
        layout.addWidget(self.repository)
        self.preview = QCheckBox("包含预发行版本")
        self.preview.setChecked(bool(host.settings.get("include_prereleases", False)))
        layout.addWidget(self.preview)
        actions = row()
        self.check_button = button("检查更新", self.check, "primary")
        self.open_button = button("打开 Release 下载页", self.open_release)
        self.copy_button = button("复制下载链接", self._copy_release, "flat")
        actions.addWidget(self.check_button)
        actions.addWidget(self.open_button)
        actions.addWidget(self.copy_button)
        actions.addStretch()
        layout.addLayout(actions)
        self.status = text_label("", "muted", wrap=True)
        layout.addWidget(self.status)
        self.progress_bar = _TransferProgress("更新检查进度", host.motion_enabled)
        layout.addWidget(self.progress_bar)
        layout.addStretch()
        self.repository.textChanged.connect(self._reset)
        self.repository.returnPressed.connect(self.check)
        self.preview.toggled.connect(self._channel_changed)
        host.jobs.progress.connect(self._progress)
        host.jobs.settled.connect(self._settled)
        self._reset()

    def _channel_changed(self, checked):
        self.host.settings["include_prereleases"] = checked
        self.host.save_settings()
        self._reset()

    def _reset(self):
        self._request = None
        self.release_url = None
        self.open_button.setEnabled(False)
        self.copy_button.setEnabled(False)
        _status(self.status, "")

    def check(self):
        try:
            repository = parse_repository(self.repository.text().strip() or DEFAULT_UPDATE_REPOSITORY)
        except ValueError as error:
            _status(self.status, str(error), "error")
            self.repository.setFocus()
            return
        self.repository.setText(repository)
        self.host.settings["update_repository"] = repository
        self.host.save_settings()
        preview = self.preview.isChecked()
        previous_request = self._request
        request = self._request = object()

        def work(progress, cancelled):
            try:
                return check_update(repository, include_prereleases=preview, progress=progress, cancelled=cancelled)
            except GitHubError as error:
                return error

        def show(result):
            if self._request is not request:
                return
            if isinstance(result, GitHubError):
                self._reset()
                _status(self.status, str(result), "error")
                return
            self.release_url = result.url
            self.open_button.setEnabled(True)
            self.copy_button.setEnabled(True)
            _status(self.status, (
                f"发现新版本 {result.tag}，可前往 Release 页面下载。" if result.newer
                else f"当前版本已是最新。此通道的最新 Release 为 {result.tag}。"
            ), "success")

        if self.host.start_job("检查 GitHub 更新", work, show, blocking=False):
            self._active_request = request
            self.check_button.setEnabled(False)
            self.check_button.setText("正在检查…")
            _status(self.status, "正在检查 GitHub 更新…")
            self.progress_bar.begin()
        else:
            self._request = previous_request

    def _progress(self, done, total, message):
        if self._active_request is not None and self._active_request is self._request:
            self.progress_bar.update_count(done, total)
            _status(self.status, str(message))

    def _settled(self, status, value):
        if self._active_request is None:
            return
        active, self._active_request = self._active_request, None
        self.check_button.setEnabled(True)
        self.check_button.setText("检查更新")
        self.progress_bar.hide()
        if active is self._request and status != "success":
            _status(self.status, str(value) or "已取消更新检查。", "error" if status == "error" else "muted")

    def _copy_release(self):
        _copy_feedback(self.copy_button, self.release_url, "复制下载链接")

    def open_release(self):
        if self.release_url and not QDesktopServices.openUrl(QUrl(self.release_url)):
            self.host.report_error(f"浏览器无法打开此下载页：{self.release_url}")


class ModelCatalogPage(Page):
    def __init__(self, host):
        super().__init__("模型库")
        self.host = host
        self.assets = ()
        self.visible_assets = ()
        self._operation = None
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
        form.addWidget(text_label("选择你信任的发布者。PT 模型可用于识别、AI 标注、训练和评估，ONNX 模型可用于 AI 标注和评估。",
                                  "muted", wrap=True))
        self.body.addWidget(controls)
        self.status = text_label("", "muted", wrap=True)
        self.progress_bar = _TransferProgress("模型库请求进度", host.motion_enabled)
        self.body.addWidget(self.progress_bar)
        self.body.addWidget(self.status)
        filters = row()
        self.search = QLineEdit()
        self.search.setAccessibleName("筛选模型附件")
        self.search.setPlaceholderText("筛选附件名称或版本")
        self.search.setClearButtonEnabled(True)
        filters.addWidget(self.search, 1)
        self.formats = QButtonGroup(self)
        for idx, caption in enumerate(("全部格式", "PT", "ONNX")):
            control = button(caption, role="chip")
            control.setCheckable(True)
            self.formats.addButton(control, idx)
            filters.addWidget(control)
        self.formats.button(0).setChecked(True)
        self.result_count = text_label("0 个", "badge")
        filters.addWidget(self.result_count)
        self.reset_filter = button("清除筛选", self._reset_filter, "flat")
        filters.addWidget(self.reset_filter)
        self.body.addLayout(filters)
        self.no_results = text_label("没有匹配的附件。试试清除筛选。", "muted", wrap=True)
        self.no_results.hide()
        self.body.addWidget(self.no_results)
        self.view, self.model = table(("模型附件", "版本", "大小", "完整性校验"))
        self.body.addWidget(self.view, 1)

        self.details = card()
        detail = row(self.details, margins=(12, 6, 12, 6))
        self.selected_name = text_label("")
        self.selected_name.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        detail.addWidget(self.selected_name, 1)
        self.receipt = text_label("", "badge")
        detail.addWidget(self.receipt)
        self.copy_digest = button("复制校验值", self._copy_digest, "flat")
        self.copy_path = button("复制路径", self._copy_path, "flat")
        detail.addWidget(self.copy_digest)
        detail.addWidget(self.copy_path)
        self.details.hide()
        self.body.addWidget(self.details)

        actions = row()
        self.download_button = button("下载到…", self.download, "primary")
        self.ai_button = button("用于 AI 标注", lambda: self.use("ai"))
        self.recognition_button = button("用于识别", lambda: self.use("recognition"))
        self.training_button = button("用于训练", lambda: self.use("training"))
        self.evaluation_button = button("用于评估", lambda: self.use("evaluation"))
        for control in (self.download_button, self.ai_button, self.recognition_button,
                        self.training_button, self.evaluation_button):
            actions.addWidget(control)
        actions.addStretch()
        self.body.addLayout(actions)
        self.repository.textChanged.connect(self._clear)
        self.repository.editingFinished.connect(self._save_repository)
        self.repository.returnPressed.connect(self.refresh)
        self.view.selectionModel().selectionChanged.connect(self._buttons)
        self.search.textChanged.connect(self._apply_filter)
        self.formats.idClicked.connect(self._apply_filter)
        host.jobs.progress.connect(self._progress)
        host.jobs.settled.connect(self._settled)
        self.sync_repository()
        self._clear()

    def sync_repository(self):
        value = str(self.host.settings.get("model_repository", ""))
        if value != self.repository.text():
            self.repository.setText(value)
        self._buttons()

    def _save_repository(self):
        value = self.repository.text().strip()
        try:
            repository = parse_repository(value) if value else ""
        except ValueError:
            return
        if repository != self.host.settings.get("model_repository", ""):
            self.host.settings["model_repository"] = repository
            self.host.save_settings()

    def _clear(self):
        self._request = None
        self.assets = ()
        configured = bool(self.repository.text().strip())
        self.fetch_button.setEnabled(configured and self._operation is None)
        _status(self.status, "点击“读取 Releases”列出此仓库发布的模型。" if configured
                else "填写公开仓库地址即可浏览其中发布的 .pt 和 .onnx 附件。")
        self._reset_filter()

    def refresh(self):
        try:
            repository = parse_repository(self.repository.text())
        except ValueError as error:
            _status(self.status, str(error), "error")
            self.repository.setFocus()
            return
        self.repository.setText(repository)
        self._save_repository()
        previous_request = self._request
        request = self._request = object()

        def work(progress, cancelled):
            try:
                return list_models(repository, progress=progress, cancelled=cancelled)
            except GitHubError as error:
                return error

        def show(result):
            if self._request is not request:
                return
            if isinstance(result, GitHubError):
                _status(self.status, str(result), "error")
                self.fetch_button.setText("重试读取")
                return
            self.assets = result
            _status(self.status, f"{repository} · {len(result)} 个模型附件" if result
                    else "此仓库的公开 Releases 中暂无可下载的 PT 或 ONNX 模型附件。")
            self._apply_filter(keep_selection=False)

        if self.host.start_job("读取 GitHub 模型目录", work, show, blocking=False):
            self._begin("catalog", request, "正在读取公开 Releases…")
            self.fetch_button.setText("正在读取…")
        else:
            self._request = previous_request

    def _reset_filter(self):
        self.formats.button(0).setChecked(True)
        self.search.clear()
        self._apply_filter()

    def _apply_filter(self, *_args, keep_selection=True):
        previous = self._selected() if keep_selection else None
        query = self.search.text().strip().casefold()
        suffix = {1: ".pt", 2: ".onnx"}.get(self.formats.checkedId())
        self.visible_assets = tuple(
            item for item in self.assets
            if (not suffix or item.name.lower().endswith(suffix)) and
            (not query or query in item.name.casefold() or query in item.tag.casefold())
        )
        self.model.set_rows((item.name, item.tag, _size(item.size), "SHA-256" if item.digest else "文件大小")
                            for item in self.visible_assets)
        for control in (self.search, *self.formats.buttons()):
            control.setEnabled(bool(self.assets))
        self.reset_filter.setEnabled(bool(query or suffix))
        self.result_count.setText(f"{len(self.visible_assets):,} 个")
        self.no_results.setVisible(bool(self.assets) and not self.visible_assets)
        if self.visible_assets:
            self.view.selectRow(self.visible_assets.index(previous) if previous in self.visible_assets else 0)
        self._buttons()

    def _selected(self):
        selected = self.view.selectionModel().selectedRows()
        if selected and 0 <= selected[0].row() < len(self.visible_assets):
            return self.visible_assets[selected[0].row()]
        return None

    @staticmethod
    def _receipt_key(model):
        identity = [model.repository.lower(), model.asset_id, model.updated, model.digest, model.size]
        return hashlib.sha256(json.dumps(identity).encode()).hexdigest()

    def _receipt(self, item):
        if item is None:
            return None
        receipts = self.host.settings.get("model_downloads", {})
        return receipts.get(self._receipt_key(item)) if isinstance(receipts, dict) else None

    def _local_path(self, item):
        saved = self._receipt(item)
        if saved:
            try:
                name, mtime = saved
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
        self.download_button.setEnabled(item is not None and self._operation is None)
        self.ai_button.setEnabled(local is not None)
        self.evaluation_button.setEnabled(local is not None)
        is_pt = local is not None and local.suffix.lower() == ".pt"
        self.recognition_button.setEnabled(is_pt)
        self.training_button.setEnabled(is_pt)
        for control in (self.ai_button, self.recognition_button, self.training_button, self.evaluation_button):
            control.setToolTip(str(local) if local else "先下载所选模型。")
        if local and local.suffix.lower() == ".onnx":
            self.recognition_button.setToolTip("模型识别需要 PT 权重文件。")
            self.training_button.setToolTip("训练需要 PT 权重文件。")
        self._show_details(item, local)

    def _show_details(self, item, local):
        self.details.setVisible(item is not None)
        if not item:
            return
        self.selected_name.setText(item.name)
        self.selected_name.setToolTip(str(local) if local else item.name)
        if local:
            verification = "SHA-256 已验证" if item.digest else "文件大小已验证"
            self.receipt.setToolTip("下载时已核对发布记录。点击复制路径可取得本地文件位置。")
        elif self._receipt(item):
            verification = "本地副本已移动或修改"
            self.receipt.setToolTip("下载凭据与当前文件不一致。")
        else:
            verification = "待下载校验"
            self.receipt.setToolTip("校验值来自 GitHub Release。")
        self.receipt.setText(verification)
        self.copy_digest.setEnabled(item.digest is not None)
        self.copy_path.setEnabled(local is not None)
        self.copy_digest.setText("复制校验值")
        self.copy_path.setText("复制路径")

    def _copy_digest(self):
        item = self._selected()
        if item and item.digest:
            _copy_feedback(self.copy_digest, item.digest, "复制校验值")

    def _copy_path(self):
        local = self._local_path(self._selected())
        if local:
            _copy_feedback(self.copy_path, str(local), "复制路径")
        else:
            self._buttons()

    def _begin(self, operation, subject, message):
        self._operation = operation, subject
        self.fetch_button.setEnabled(False)
        self._buttons()
        _status(self.status, message)
        self.progress_bar.begin()

    def _progress(self, done, total, message):
        if self._operation is not None:
            operation, subject = self._operation
            self.progress_bar.update_count(done, total)
            if operation == "download" or subject is self._request:
                _status(self.status, str(message))

    def _settled(self, status, value):
        if self._operation is None:
            return
        operation, subject = self._operation
        self._operation = None
        self.progress_bar.hide()
        self.fetch_button.setText("读取 Releases")
        self.fetch_button.setEnabled(bool(self.repository.text().strip()))
        self.download_button.setText("下载到…")
        self._buttons()
        if status != "success" and (operation == "download" or subject is self._request):
            _status(self.status, str(value) or "操作已取消。", "error" if status == "error" else "muted")
            if status == "error" and operation == "download":
                self.download_button.setText("重试下载…")

    def download(self):
        item = self._selected()
        if item is None or self.host.busy:
            return
        last_dir = str(self.host.settings.get("model_directory", Path.home() / "Downloads"))
        folder = QFileDialog.getExistingDirectory(self, "选择模型保存目录", last_dir)
        if not folder:
            return
        self.host.settings["model_directory"] = folder
        self.host.save_settings()

        def work(progress, cancelled):
            return download_model(item, folder, progress=progress, cancelled=cancelled)

        def saved(path):
            receipts = self.host.settings.get("model_downloads")
            if not isinstance(receipts, dict):
                receipts = self.host.settings["model_downloads"] = {}
            receipts[self._receipt_key(item)] = [str(path), path.stat().st_mtime_ns]
            self.host.save_settings()
            self._buttons()
            if self._selected() == item:
                _status(self.status, f"模型已保存到 {path}", "success")
            self.host.notice(f"已下载 {item.name}")

        if self.host.start_job("下载模型", work, saved, notify=True, blocking=False):
            self._begin("download", item, f"正在准备下载 {item.name}…")
            self.download_button.setText("正在下载…")

    def use(self, purpose):
        local = self._local_path(self._selected())
        if local is None:
            self._buttons()
            self.host.report_error("模型文件已移动或发生变化，请重新下载。")
        elif purpose in ("ai", "evaluation") or local.suffix.lower() == ".pt":
            self.host.use_model(local, purpose)


def _size(value):
    if value >= 1024 ** 2:
        return f"{value / 1024 ** 2:.1f} MiB"
    if value >= 1024:
        return f"{value / 1024:.1f} KiB"
    return f"{value} B"
