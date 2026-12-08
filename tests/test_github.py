import hashlib
import io
import json
from urllib.error import HTTPError, URLError
from urllib.parse import quote

import pytest


REPO = "publisher/BoxLens"
BASE = f"https://github.com/{REPO}/releases"
DATA = b"test model bytes"
DIGEST = "sha256:" + hashlib.sha256(DATA).hexdigest()


def asset(name="模型.pt", tag="v1", **extra):
    return dict({"name": name, "id": 42, "size": len(DATA), "state": "uploaded",
                 "digest": DIGEST, "browser_download_url": f"{BASE}/download/{tag}/{quote(name)}"}, **extra)


def release(tag, assets=(), **extra):
    return dict({"tag_name": tag, "html_url": f"{BASE}/tag/{tag}", "draft": False,
                 "prerelease": False, "assets": list(assets)}, **extra)


class Response(io.BytesIO):
    def __init__(self, body, url, headers):
        super().__init__(body)
        self.url, self.headers = url, headers


def network(monkeypatch, *replies):
    from boxlens import github
    pending = iter(replies)
    calls = []

    def opened(request, channel):
        calls.append((request, channel))
        assert request.get_method() == "GET"
        response = next(pending)
        if isinstance(response, Exception):
            raise response
        body, headers = response if isinstance(response, tuple) else (response, {})
        if not isinstance(body, bytes):
            body = json.dumps(body).encode()
        return Response(body, request.full_url, headers)

    monkeypatch.setattr(github, "_open", opened)
    return calls


def test_stable_and_prerelease_comparison_across_pages(monkeypatch):
    from boxlens.github import check_update
    releases = [release("v1.9"), release("v1.11.0-rc.2", prerelease=True),
                release("daily"), release("v99.0", draft=True)]
    pages = [(releases, {"Link": '<https://api.github.com/repos/publisher/BoxLens/releases?page=2>; rel="next"'}),
             [release("v1.10")]]
    calls = network(monkeypatch, *pages, *pages, *pages)
    normal = check_update(REPO, "1.9.1")
    assert normal.newer and normal.tag == "v1.10" and normal.url == f"{BASE}/tag/v1.10"
    preview = check_update(REPO, "1.9", include_prereleases=True)
    assert preview.tag == "v1.11.0-rc.2"
    assert not check_update(REPO, "1.10.0").newer
    assert len(calls) == 6
    assert "page=2" in calls[1][0].full_url


@pytest.mark.parametrize("error,code", [
    ([], "no_release"),
    (HTTPError("https://api.github.com", 404, "", {}, None), "repository"),
    (HTTPError("https://api.github.com", 403, "", {"X-RateLimit-Remaining": "0"}, None), "rate_limit"),
    (HTTPError("https://api.github.com", 429, "", {}, None), "rate_limit"),
    (URLError("timed out"), "network"),
])
def test_no_release_repository_rate_limit_and_network_have_distinct_results(monkeypatch, error, code):
    from boxlens.github import GitHubError, check_update
    network(monkeypatch, error)
    with pytest.raises(GitHubError) as report:
        check_update(REPO, "0.1.0")
    assert report.value.code == code


@pytest.mark.parametrize("value", ["https://github.com.evil/a/b", "ftp://github.com/a/b",
                                   "https://me@github.com/a/b", "a/../b", "a/b/releases",
                                   "a/b?redirect=anything", "a/%2e%2e", "a/.."])
def test_repository_input_rejects_extra_url_components(value):
    from boxlens.github import parse_repository
    with pytest.raises(ValueError):
        parse_repository(value)
    assert parse_repository(f"https://github.com/{REPO}/") == REPO


def test_catalog_only_lists_safe_assets_of_published_releases(monkeypatch):
    from boxlens.github import list_models
    attachments = [asset(), asset("验证.onnx"), asset("README.md"), asset("NUL.pt"),
                   asset("CON.extra.pt"), asset("../other.pt"), asset("COM¹.pt"),
                   asset("a:b.pt"), asset("not ready.pt", state="open"), asset("bad?.onnx"),
                   asset("remote.pt", browser_download_url="https://evil.example/a.pt"),
                   asset("swapped.pt", browser_download_url=f"{BASE}/download/v1/different.pt"),
                   asset("a.pt", digest="sha256:invalid")]
    network(monkeypatch, [release("v1", attachments), release("v2", [asset("private.pt", "v2")], draft=True)])
    models = list_models(REPO)
    assert [(entry.name, entry.tag) for entry in models] == [("模型.pt", "v1"), ("验证.onnx", "v1")]


def test_untrusted_release_page_never_reaches_open_browser(monkeypatch):
    from boxlens.github import GitHubError, check_update
    network(monkeypatch, [release("v99", html_url="https://other.example/")])
    with pytest.raises(GitHubError):
        check_update(REPO, "1")


def test_multi_chunk_http_release_listing_is_decoded(monkeypatch):
    from http.client import HTTPResponse
    from boxlens import github
    from boxlens.github import check_update
    payload = json.dumps([release("v4.3")]).encode()
    parts = [payload[:20], payload[20:]]
    framed = b"".join(f"{len(p):x}\r\n".encode() + p + b"\r\n" for p in parts)
    raw = b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n" + framed + b"0\r\n\r\n"

    class Socket:
        def makefile(self, mode):
            return io.BytesIO(raw)

    response = HTTPResponse(Socket())
    response.begin()
    monkeypatch.setattr(github, "_open", lambda request, channel: response)
    assert check_update(REPO, "1").tag == "v4.3"


def test_secondary_limit_reported_without_rate_limit_headers(monkeypatch):
    from boxlens.github import GitHubError, check_update
    headers = {"X-RateLimit-Remaining": "10"}
    body = io.BytesIO(b'{"message":"You have exceeded a secondary rate limit."}')
    network(monkeypatch, HTTPError("https://api.github.com", 403, "", headers, body))
    with pytest.raises(GitHubError) as report:
        check_update(REPO, "1.0.0")
    assert report.value.code == "rate_limit"


@pytest.mark.parametrize("url", ["http://github.com/p/a", "https://github.com.evil/p/a",
    "https://evil@github.com/p/a", "https://release-assets.githubusercontent.com:444/a",
    "https://raw.githubusercontent.com/p/r/main/file.pt"])
def test_untrusted_asset_redirects_are_rejected_before_following(url):
    from urllib.request import Request
    from boxlens.github import GitHubError, _Redirects
    req = Request(BASE + "/download/v1/model.pt")
    with pytest.raises(GitHubError):
        _Redirects("asset").redirect_request(req, None, 302, "Found", {}, url)


def test_verified_download_no_overwrite_and_no_staging_left(tmp_path, monkeypatch):
    from boxlens.github import download_model, list_models
    network(monkeypatch, [release("v1", [asset()])], DATA)
    model, = list_models(REPO)
    path = download_model(model, tmp_path)
    assert path.name == "模型.pt" and path.read_bytes() == DATA
    with pytest.raises(FileExistsError):
        download_model(model, tmp_path)
    assert list(tmp_path.iterdir()) == [path]


@pytest.mark.parametrize("body", [b"x", b"X" * len(DATA)])
def test_download_rejects_truncated_or_wrong_digest(tmp_path, monkeypatch, body):
    from boxlens.github import GitHubError, download_model, list_models
    network(monkeypatch, [release("v1", [asset()])], body)
    model, = list_models(REPO)
    with pytest.raises(GitHubError):
        download_model(model, tmp_path)
    assert not list(tmp_path.iterdir())


def test_cancel_or_competing_file_preserves_destination(tmp_path, monkeypatch):
    from boxlens.data import Cancelled
    from boxlens.github import download_model, list_models
    network(monkeypatch, [release("v1", [asset(digest=None)])], DATA, DATA)
    model, = list_models(REPO)
    progress_events = []
    with pytest.raises(Cancelled):
        download_model(model, tmp_path, progress=lambda d,t,m: progress_events.append(d),
                       cancelled=lambda: any(progress_events))
    assert not list(tmp_path.iterdir())
    path = tmp_path / model.name
    with pytest.raises(FileExistsError):
        download_model(model, tmp_path, progress=lambda d,t,m: path.write_bytes(b"saved by another app") if d else None)
    assert list(tmp_path.iterdir()) == [path] and path.read_bytes() == b"saved by another app"


@pytest.fixture
def ui_host(tmp_path):
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])

    class Host:
        settings = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
        used = []

        def start_job(self, title, work, callback, **options):
            callback(work(lambda *args: None, lambda: False))
            return True

        def notice(self, msg):
            pass

        def report_error(self, msg):
            pytest.fail(msg)

        def use_model(self, path, purpose):
            self.used.append((path, purpose))

    yield Host()
    app.processEvents()


def test_updates_panel_checks_official_repo_and_opens_verified_page(ui_host, monkeypatch):
    from boxlens.ui.github import UpdatesPanel
    from boxlens import github
    from PySide6.QtGui import QDesktopServices
    url = "https://github.com/SheldonPei/BoxLens/releases/tag/v10.0.0"
    calls = network(monkeypatch, [release("v10.0.0", html_url=url)])
    opened = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda link: opened.append(link.toString()) or True)
    panel = UpdatesPanel(ui_host)
    assert not panel.open_button.isEnabled()
    panel.check_button.click()
    assert f"/repos/{github.DEFAULT_UPDATE_REPOSITORY}/releases" in calls[0][0].full_url
    assert panel.open_button.isEnabled() and "v10.0.0" in panel.status.text()
    panel.open_button.click()
    assert opened == [url]


def test_model_catalog_syncs_repository_and_hands_off_downloaded_assets(ui_host, tmp_path, monkeypatch):
    from boxlens.ui.github import ModelCatalogPage
    from PySide6.QtWidgets import QFileDialog
    network(monkeypatch, [release("v1", [asset(), asset("镜头.onnx", id=45)])], DATA, DATA)
    model_dir = tmp_path / "模型"
    model_dir.mkdir()
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *args: str(model_dir))
    page = ModelCatalogPage(ui_host)
    assert not page.fetch_button.isEnabled()
    ui_host.settings.setValue("github/modelRepository", REPO)
    page.sync_repository()
    page.fetch_button.click()
    assert page.model.rowCount() == 2
    page.view.selectRow(0)
    page.download_button.click()
    assert page.ai_button.isEnabled() and page.training_button.isEnabled()
    page.training_button.click()
    page.ai_button.click()
    assert ui_host.used == [(model_dir / "模型.pt", "training"), (model_dir / "模型.pt", "ai")]
    page.view.selectRow(1)
    page.download_button.click()
    assert not page.training_button.isEnabled()
    ui_host.settings.setValue("github/modelRepository", "next/project")
    page.sync_repository()
    assert page.model.rowCount() == 0 and not page.ai_button.isEnabled()
