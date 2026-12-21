from threading import Event
from types import SimpleNamespace

from PyQt6.QtWidgets import QApplication

from boxlens.environment import EnvironmentCheck
from boxlens.github import GitHubError, ModelAsset, Update
from conftest import wait_for


def test_model_catalog_uses_real_progress_filters_and_copies_release_checksum(window, monkeypatch):
    repository = "example/models"
    checksum = "sha256:" + "a" * 64
    assets = (
        ModelAsset(repository, "v1", 1, "detector.pt", "", 12, checksum, ""),
        ModelAsset(repository, "v2", 2, "detector.onnx", "", 18, None, ""),
    )
    release = Event()
    copied = []

    def fetch(_repo, *, progress, cancelled):
        progress(1, 2, "正在读取发行记录")
        while not release.wait(.01):
            if cancelled():
                break
        return assets

    monkeypatch.setattr("boxlens.ui.github.list_models", fetch)
    monkeypatch.setattr(QApplication, "clipboard", lambda: SimpleNamespace(setText=copied.append))
    window.settings["model_repository"] = repository
    window.show_page("models")
    page = window.pages["models"]
    page.fetch_button.click()
    try:
        wait_for(lambda: page.progress_bar.maximum() == 1000)
        assert page.progress_bar.isVisible()
        assert not page.fetch_button.isEnabled()
    finally:
        release.set()
    wait_for(lambda: not window.busy)
    assert page.progress_bar.isHidden()
    assert page.result_count.text() == "2 个"
    assert page.receipt.text() == "待下载校验"
    page.copy_digest.click()
    assert copied == [checksum]
    assert "已复制" in page.copy_digest.text()
    assert not page.copy_path.isEnabled()

    page.formats.button(2).click()
    assert page.visible_assets == (assets[1],)
    assert page.result_count.text() == "1 个"
    page.search.setText("v1")
    assert page.no_results.isVisible()
    assert page.visible_assets == ()
    assert not page.download_button.isEnabled()
    page.reset_filter.click()
    assert not page.no_results.isVisible()
    assert page.visible_assets == assets


def test_environment_filters_attention_and_copies_current_detail(window, monkeypatch):
    monkeypatch.setattr("boxlens.ui.environment.check_environment", lambda **_options: (
        EnvironmentCheck("CUDA", "warning", "没有可用设备。"),
        EnvironmentCheck("PyTorch", "ok", "2.15.0"),
    ))
    copied = []
    monkeypatch.setattr(QApplication, "clipboard", lambda: SimpleNamespace(setText=copied.append))
    panel = window.pages["overview"].environment
    panel.refresh_button.click()
    wait_for(lambda: bool(panel.results))
    assert len(panel.model.rows) == 2
    panel.attention.click()
    assert [row[0] for row in panel.model.rows] == ["CUDA"]
    panel.view.setCurrentIndex(panel.model.index(0, 0))
    assert panel.detail_state.text() == "注意"
    panel.copy_detail.click()
    assert copied == ["没有可用设备。"]
    assert "已复制" in panel.copy_detail.text()
    panel._hide_detail()
    assert not panel.details.isVisible()
    panel.attention.click()
    assert len(panel.model.rows) == 2


def test_update_failure_and_retry_show_status_and_copies_download_url(window, monkeypatch):
    url = "https://github.com/example/tool/releases/tag/v4"
    values = iter((GitHubError("network", "暂时无法连接。"), Update("v4", url, True)))
    copied = []

    def check(_repo, **_options):
        value = next(values)
        if isinstance(value, GitHubError):
            raise value
        return value

    monkeypatch.setattr("boxlens.ui.github.check_update", check)
    monkeypatch.setattr(QApplication, "clipboard", lambda: SimpleNamespace(setText=copied.append))
    window.show_page("settings")
    tabs = window.pages["settings"].tabs
    tabs.setCurrentIndex(2)
    panel = tabs.widget(2)
    panel.check_button.click()
    wait_for(lambda: not window.busy)
    assert panel.status.property("role") == "error"
    assert not panel.copy_button.isEnabled()
    panel.check_button.click()
    wait_for(lambda: not window.busy)
    assert panel.status.property("role") == "success"
    panel.copy_button.click()
    assert copied == [url]
