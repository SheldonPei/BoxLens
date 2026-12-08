"""Read public GitHub Releases and download selected model attachments."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
from http.client import HTTPException
import json
import os
from pathlib import Path, PureWindowsPath
import re
from tempfile import NamedTemporaryFile
from urllib.error import HTTPError
from urllib.parse import unquote, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from packaging.version import InvalidVersion, Version

from . import __version__
from .data import Cancelled


DEFAULT_UPDATE_REPOSITORY = "SheldonPei/BoxLens"
_HOSTS = {"api": {"api.github.com"}, "asset": {"github.com", "release-assets.githubusercontent.com",
          "objects.githubusercontent.com", "github-releases.githubusercontent.com"}}


class GitHubError(RuntimeError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Update:
    tag: str
    url: str
    newer: bool


@dataclass(frozen=True)
class ModelAsset:
    repository: str
    tag: str
    asset_id: int
    name: str
    url: str
    size: int
    digest: str | None
    updated: str


def _secure_url(url, allowed_hosts):
    if not isinstance(url, str) or re.search(r"[\x00-\x20\\\x7f]", url):
        raise ValueError("链接含无效字符。")
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.netloc.lower() not in allowed_hosts or parts.fragment:
        raise ValueError("仅允许 GitHub 官方 HTTPS 链接。")
    return parts


def parse_repository(value: str) -> str:
    value = value.strip()
    if "://" in value:
        parts = _secure_url(value, {"github.com"})
        if parts.query:
            raise ValueError("仓库地址不能包含查询参数。")
        value = parts.path.removeprefix("/")
    value = value.removesuffix("/")
    pattern = r"[a-zA-Z0-9](?:[a-zA-Z0-9-]*[a-zA-Z0-9])?/[a-zA-Z0-9._-]+"
    if not re.fullmatch(pattern, value) or value.split("/")[-1] in {".", ".."}:
        raise ValueError("请填写 GitHub 的 用户名/仓库名 或仓库主页网址。")
    return value


class _Redirects(HTTPRedirectHandler):
    def __init__(self, channel):
        self.channel = channel

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        try:
            _secure_url(newurl, _HOSTS[self.channel])
        except ValueError as error:
            raise GitHubError("url", "GitHub 重定向到了不受支持的下载地址。") from error
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _open(request, channel):
    return build_opener(_Redirects(channel)).open(request, timeout=20)


@contextmanager
def _response(url, channel):
    _secure_url(url, _HOSTS[channel])
    request = Request(url, headers={
        "User-Agent": f"BoxLens/{__version__}",
        "Accept": "application/vnd.github+json" if channel == "api" else "application/octet-stream",
    }, method="GET")
    try:
        response = _open(request, channel)
    except HTTPError as error:
        with error:
            explanation = _read(error, 8192).lower() if error.code == 403 else b""
        if error.code == 429 or (error.code == 403 and
                (error.headers.get("X-RateLimit-Remaining") == "0" or error.headers.get("Retry-After")
                 or b"rate limit" in explanation)):
            raise GitHubError("rate_limit", "GitHub 请求次数已达上限，请稍后重试。") from error
        if error.code == 404:
            if channel == "api":
                raise GitHubError("repository", "找不到公开仓库，请检查仓库地址及可见性。") from error
            raise GitHubError("asset", "模型附件不存在，请刷新目录。") from error
        raise GitHubError("http", f"GitHub 返回 HTTP {error.code}，请检查仓库及网络后重试。") from error
    except (OSError, HTTPException) as error:
        raise GitHubError("network", f"连接 GitHub 失败，请检查网络后重试。{error}") from error
    with response:
        yield response


def _read(response, size=None):
    try:
        return response.read() if size is None else response.read(size)
    except (OSError, HTTPException) as error:
        raise GitHubError("network", f"接收 GitHub 数据失败。{error}") from error


def _check_cancelled(cancelled):
    if cancelled and cancelled():
        raise Cancelled("已取消 GitHub 请求。")


def _releases(repository, progress, cancelled):
    page = 1
    while True:
        _check_cancelled(cancelled)
        if progress:
            progress(0, 0, f"正在读取 {repository} 的第 {page} 页发行记录")
        url = f"https://api.github.com/repos/{repository}/releases?per_page=100&page={page}"
        with _response(url, "api") as response:
            try:
                entries = json.loads(_read(response))
            except (UnicodeDecodeError, json.JSONDecodeError) as error:
                raise GitHubError("format", "GitHub 返回的发行记录格式异常。") from error
            if not isinstance(entries, list) or not all(isinstance(item, dict) for item in entries):
                raise GitHubError("format", "GitHub 返回的发行记录格式异常。")
            more = 'rel="next"' in response.headers.get("Link", "")
        _check_cancelled(cancelled)
        yield from (entry for entry in entries if not entry.get("draft"))
        if not more:
            return
        page += 1


def _release_link(repository, tag, url, filename=None):
    parts = _secure_url(url, {"github.com"})
    if not isinstance(tag, str) or not tag or re.search(r"[\x00-\x1f\\\x7f]", tag):
        raise ValueError("无效 Release 标签。")
    if any(part in {"", ".", ".."} for part in tag.split("/")):
        raise ValueError("无效 Release 标签。")
    path = unquote(parts.path)
    prefix = f"/{repository}/releases/"
    suffix = f"tag/{tag}" if filename is None else f"download/{tag}/{filename}"
    if parts.query or path[:len(prefix)].casefold() != prefix.casefold() or path[len(prefix):] != suffix:
        raise ValueError("Release 链接与所选仓库、版本或附件不符。")
    return url


def check_update(repository, installed_version=__version__, *, include_prereleases=False,
                 progress=None, cancelled=None) -> Update:
    repository = parse_repository(repository)
    current = Version(installed_version)
    latest = None
    for entry in _releases(repository, progress, cancelled):
        tag = entry.get("tag_name")
        try:
            version = Version(tag) if isinstance(tag, str) else None
        except InvalidVersion:
            continue
        if version is None or ((entry.get("prerelease") or version.is_prerelease) and not include_prereleases):
            continue
        try:
            url = _release_link(repository, tag, entry.get("html_url"))
        except ValueError as error:
            raise GitHubError("url", str(error)) from error
        if latest is None or version > latest[0]:
            latest = (version, Update(tag, url, version > current))
    if latest is None:
        raise GitHubError("no_release", "仓库尚无符合当前版本通道的发行版。")
    return latest[1]


def _valid_model_name(name):
    if not isinstance(name, str) or not name or re.search(r'[<>:"/\\|?*\x00-\x1f\x7f]', name):
        return False
    path = PureWindowsPath(name)
    try:
        length = len(name.encode("utf-16-le")) // 2
    except UnicodeEncodeError:
        return False
    return (path.suffix.lower() in {".pt", ".onnx"} and len(path.parts) == 1 and length <= 255
            and not path.is_reserved() and not name.endswith((" ", ".")))


def _validate_asset(model):
    if not _valid_model_name(model.name):
        raise ValueError("无效的 Windows 模型文件名。")
    if type(model.size) is not int or model.size <= 0 or type(model.asset_id) is not int or model.asset_id <= 0:
        raise ValueError("模型附件的大小或编号无效。")
    if model.digest is not None and not re.fullmatch(r"sha256:[a-fA-F0-9]{64}", model.digest):
        raise ValueError("附件缺少可识别的 SHA-256 指纹。")
    _release_link(parse_repository(model.repository), model.tag, model.url, model.name)


def list_models(repository, *, progress=None, cancelled=None) -> tuple[ModelAsset, ...]:
    repository = parse_repository(repository)
    results = []
    for release in _releases(repository, progress, cancelled):
        for item in release.get("assets", ()):
            if not isinstance(item, dict) or item.get("state") != "uploaded":
                continue
            model = ModelAsset(repository, release.get("tag_name"), item.get("id"), item.get("name"),
                               item.get("browser_download_url"), item.get("size"), item.get("digest"),
                               item.get("updated_at", ""))
            try:
                _validate_asset(model)
            except (TypeError, ValueError):
                continue
            results.append(model)
    return tuple(results)


def download_model(model: ModelAsset, directory, *, progress=None, cancelled=None) -> Path:
    _validate_asset(model)
    folder = Path(directory).resolve(strict=True)
    if not folder.is_dir():
        raise NotADirectoryError(folder)
    path = folder / model.name
    if os.path.lexists(path):
        raise FileExistsError(f"目标文件已存在：{path}")
    _check_cancelled(cancelled)
    digest = hashlib.sha256()
    received = 0
    temp = None
    try:
        with _response(model.url, "asset") as response:
            with NamedTemporaryFile(dir=folder, prefix=".boxlens-", suffix=".part", delete=False) as stream:
                temp = Path(stream.name)
                while True:
                    _check_cancelled(cancelled)
                    chunk = _read(response, 256 * 1024)
                    if not chunk:
                        break
                    received += len(chunk)
                    if received > model.size:
                        raise GitHubError("integrity", "下载文件比 Release 记录的大小更大。")
                    stream.write(chunk)
                    digest.update(chunk)
                    if progress:
                        progress(1000 * received // model.size, 1000, f"{model.name} · {received:,} / {model.size:,} 字节")
                stream.flush()
                os.fsync(stream.fileno())
        if received != model.size:
            raise GitHubError("integrity", "下载未完成，文件大小与 Release 记录不一致。")
        if model.digest and f"sha256:{digest.hexdigest()}" != model.digest.lower():
            raise GitHubError("integrity", "SHA-256 校验失败，模型与 Release 附件不符。")
        _check_cancelled(cancelled)
        if os.name == "nt":
            os.rename(temp, path)
        else:
            os.link(temp, path)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
    return path
