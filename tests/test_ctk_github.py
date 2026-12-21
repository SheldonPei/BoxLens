import tkinter as tk

import customtkinter as ctk
import pytest

from test_github import DATA, REPO, asset, network, release


@pytest.fixture(scope="module")
def root_window():
    try:
        root = ctk.CTk()
    except tk.TclError as error:
        if "display" in str(error).lower():
            pytest.skip(f"Tk display unavailable: {error}")
        raise
    root.withdraw()
    yield root
    for callback in root.tk.splitlist(root.tk.call("after", "info")):
        root.after_cancel(callback)
    root.destroy()


@pytest.fixture
def ui(root_window):
    class Host:
        def __init__(self):
            self.settings = {}
            self.used = []
            self.errors = []
            self.pending = []
            self.defer_jobs = False

        def save_settings(self):
            pass

        def start_job(self, title, work, done, **options):
            if self.pending:
                return False
            result = work(lambda *_: None, lambda: False)
            if self.defer_jobs:
                self.pending.append(lambda: done(result))
            else:
                done(result)
            return True

        def notice(self, message):
            pass

        def report_error(self, message):
            self.errors.append(message)

        def use_model(self, path, purpose):
            self.used.append((path, purpose))

    yield root_window, Host()
    for child in root_window.winfo_children():
        child.destroy()
    root_window.update_idletasks()


def test_update_opens_verified_release_and_ignores_stale_result(ui, monkeypatch):
    from boxlens.ctk_ui import github

    root, host = ui
    url = "https://github.com/SheldonPei/BoxLens/releases/tag/v10.0.0"
    releases = [release("v10.0.0", html_url=url)]
    next_release = [release("v11.0.0", html_url=url.replace("v10.0.0", "v11.0.0"))]
    calls = network(monkeypatch, releases, next_release, releases)
    opened = []
    monkeypatch.setattr(github.webbrowser, "open", lambda link: opened.append(link) or True)

    panel = github.UpdatesPanel(root, host)
    assert panel.open_button.cget("state") == "disabled"
    panel.check_button.invoke()
    assert "/repos/SheldonPei/BoxLens/releases" in calls[0][0].full_url
    assert "v10.0.0" in panel.status.cget("text")
    panel.open_button.invoke()
    assert opened == [url]

    host.defer_jobs = True
    panel.check()
    panel.check()
    host.pending.pop()()
    assert panel.open_button.cget("state") == "normal"
    assert "v11.0.0" in panel.status.cget("text")

    panel.check()
    panel.preview.toggle()
    host.pending.pop()()
    assert panel.open_button.cget("state") == "disabled"
    assert host.settings["include_prereleases"] is True


def test_catalog_reuses_download_receipt_and_rejects_changed_file(ui, tmp_path, monkeypatch):
    from boxlens.ctk_ui import github

    root, host = ui
    releases = [release("v1", [asset(), asset("镜头.onnx", id=45)])]
    network(monkeypatch, releases, DATA, DATA, releases)
    monkeypatch.setattr(github.filedialog, "askdirectory", lambda **kwargs: str(tmp_path))

    page = github.ModelCatalogPage(root, host)
    assert page.fetch_button.cget("state") == "disabled"
    host.settings["model_repository"] = REPO
    page.sync_repository()
    page.fetch_button.invoke()
    assert [item.name for item in page.assets] == ["模型.pt", "镜头.onnx"]

    page.download_button.invoke()
    downloaded = tmp_path / "模型.pt"
    assert downloaded.read_bytes() == DATA
    assert page.training_button.cget("state") == "normal"
    page.training_button.invoke()
    assert page.recognition_button.cget("state") == "normal"
    page.recognition_button.invoke()
    assert host.used == [(downloaded, "training"), (downloaded, "recognition")]

    page.view.select(1)
    page.download_button.invoke()
    assert page.ai_button.cget("state") == "normal"
    assert page.training_button.cget("state") == "disabled"
    assert page.recognition_button.cget("state") == "disabled"

    reopened = github.ModelCatalogPage(root, host)
    reopened.refresh()
    reopened.ai_button.invoke()
    assert host.used[-1] == (downloaded, "ai")
    downloaded.write_bytes(b"changed")
    reopened.ai_button.invoke()
    assert len(host.used) == 3 and host.errors
    assert reopened.ai_button.cget("state") == "disabled"

    host.settings["model_repository"] = "next/project"
    reopened.sync_repository()
    assert not reopened.assets
    assert reopened.download_button.cget("state") == "disabled"
