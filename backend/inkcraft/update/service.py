"""Find, download and verify new releases while the server runs. Installing happens on restart.

What to install, and its SHA-256, is always read from api.github.com over TLS. A mirror only ever
delivers the bytes of the package, so it cannot slip in a different one.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
import logging
from pathlib import Path
import threading
import time
from typing import Any
from urllib.parse import urlsplit
import zipfile

import httpx2

from inkcraft import __version__
from inkcraft.api.schemas import UpdateSettings
from inkcraft.core.events import EventBus
from inkcraft.update.apply import has_breakpoint
from inkcraft.update.bundle import (
    ASSET_NAME,
    UpdateError,
    file_sha256,
    installed_manifest,
    is_newer,
    read_json,
    read_package,
    staging_dir,
    version_key,
    write_json,
)
from inkcraft.update.changelog import read_changelog

logger = logging.getLogger(__name__)

API_ROOT = "https://api.github.com"
FIRST_CHECK_DELAY_S = 60.0
WAKE_INTERVAL_S = 600.0
CHECK_INTERVAL_S = 24 * 3600.0
RETRY_INTERVAL_S = 6 * 3600.0
# Tried in this order after GitHub in "auto" mode
MIRRORS = (
    "https://gh-proxy.com/",
    "https://gh-proxy.org/",
    "https://github.ednovas.xyz/",
    "https://ghfast.top/",
)
# A source this slow is given up for the next one
SOURCE_TIMEOUT_S = 300.0
MAX_PACKAGE_BYTES = 512 * 1024**2
MAX_RELEASES_SHOWN = 10


class DownloadPostponed(UpdateError):
    """A writing job started; the download is repeated later."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def check_urls(settings: UpdateSettings) -> None:
    """Raise when the address that the chosen proxy mode needs is unusable."""
    if settings.proxy_mode == "mirror":
        _require_plain_url(settings.mirror_url, ("https",), "镜像源地址")
    elif settings.proxy_mode == "proxy":
        _require_plain_url(settings.proxy_url, ("http", "https"), "HTTP 代理地址")


def _require_plain_url(value: str, schemes: tuple[str, ...], label: str) -> None:
    try:
        url = urlsplit(value)
        valid = url.scheme in schemes and bool(url.hostname) and url.port != 0
    except ValueError:
        valid = False
    if not valid or url.query or url.fragment or any(c.isspace() for c in value):
        raise UpdateError(f"{label}应以 {' 或 '.join(f'{s}://' for s in schemes)} 开头")
    if url.username or url.password:
        raise UpdateError(f"{label}不支持带用户名和密码")


class UpdateService:
    """Update settings, the state shown in the workbench, and the background check."""

    def __init__(
        self,
        *,
        root_dir: Path,
        data_dir: Path,
        db_path: Path,
        event_bus: EventBus,
        is_writing: Callable[[], bool],
        has_launcher: bool,
        current_version: str = __version__,
        transport: httpx2.BaseTransport | None = None,
    ) -> None:
        self._root = root_dir
        self._folder = staging_dir(root_dir)
        self._settings_path = data_dir / "update_settings.json"
        self._db_path = db_path
        self._bus = event_bus
        self._is_writing = is_writing
        self._transport = transport
        self.current_version = current_version

        self._lock = threading.RLock()  # guards the fields below
        self._work = threading.Lock()  # one check or download at a time
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

        if installed_manifest(root_dir) is None:
            self._blocked: str | None = "source"
        else:
            self._blocked = None if has_launcher else "launcher"
        self._settings = self._load_settings()
        self._phase = "idle"
        self._progress = 0.0
        self._error: str | None = None
        self._checked_at: datetime | None = None
        self._releases: list[dict[str, Any]] = []
        self._package: dict[str, Any] | None = None

    # ------------------------------------------------------------------
    # State
    # ------------------------------------------------------------------

    def _load_settings(self) -> UpdateSettings:
        raw = read_json(self._settings_path)
        if raw is not None:
            try:
                return UpdateSettings.model_validate(raw)
            except ValueError:
                logger.warning("Ignoring invalid update settings in %s", self._settings_path)
        return UpdateSettings()

    @property
    def settings(self) -> UpdateSettings:
        with self._lock:
            return self._settings

    def status(self) -> dict[str, Any]:
        result = read_json(self._folder / "result.json") if self._blocked != "source" else None
        ready = self._ready_version()
        waiting = ready is not None and has_breakpoint(self._db_path)
        with self._lock:
            latest = self._releases[0] if self._releases else None
            return {
                "current_version": self.current_version,
                "settings": self._settings.model_dump(),
                "phase": self._phase,
                "progress": self._progress,
                "error": self._error,
                "checked_at": self._checked_at.isoformat(timespec="seconds") if self._checked_at else None,
                "latest_version": latest["version"] if latest else None,
                "releases": list(self._releases),
                "has_package": self._package is not None,
                "package_size": self._package["size"] if self._package else None,
                "ready_version": ready,
                "waits_for_job": waiting,
                "install_blocked": self._blocked,
                "last_result": {k: result[k] for k in ("version", "ok", "message", "finished_at")}
                if result and result.keys() >= {"version", "ok", "message", "finished_at"}
                else None,
            }

    def _pending(self) -> dict[str, Any] | None:
        return read_json(self._folder / "pending.json") if self._blocked is None else None

    def _ready_version(self) -> str | None:
        pending = self._pending()
        version = str(pending.get("version", "")) if pending else ""
        return version if is_newer(version, self.current_version) else None

    def _publish(self) -> None:
        self._bus.publish("update.status", self.status())

    def _set(self, **changes: Any) -> None:
        with self._lock:
            for name, value in changes.items():
                setattr(self, f"_{name}", value)
        self._publish()

    def changelog(self, since: str | None = None) -> list[dict[str, Any]]:
        """Notes of the running version and earlier ones, from the shipped changelog."""
        return read_changelog(self._root / "CHANGELOG.md", current=self.current_version, since=since)

    # ------------------------------------------------------------------
    # Background check
    # ------------------------------------------------------------------

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, daemon=True, name="update-check")
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        delay = FIRST_CHECK_DELAY_S
        next_check = 0.0
        while not self._stop.wait(delay):
            delay = WAKE_INTERVAL_S
            if self._is_writing() or not self.settings.check_enabled:
                continue
            try:
                if time.monotonic() >= next_check:
                    next_check = time.monotonic() + RETRY_INTERVAL_S
                    self.check()
                    next_check = time.monotonic() + CHECK_INTERVAL_S
                if self._wants_auto_download():
                    try:
                        self.download()
                    except DownloadPostponed:
                        continue
                    except Exception:
                        # The next check clears the error, after which the download is tried again.
                        next_check = min(next_check, time.monotonic() + RETRY_INTERVAL_S)
                        raise
            except UpdateError as exc:
                logger.info("Update check: %s", exc)
            except Exception:
                logger.exception("Update check failed")

    def _wants_auto_download(self) -> bool:
        with self._lock:
            if not self._settings.auto_install or self._blocked or self._package is None or self._error:
                return False
            version = self._package["version"]
        failed = read_json(self._folder / "result.json")
        if failed and not failed.get("ok") and failed.get("version") == version:
            return False  # it did not work once; only try again when asked to
        return self._ready_version() != version

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------

    @contextmanager
    def _exclusive(self) -> Iterator[None]:
        """Refuse instead of waiting: a download can take minutes."""
        if not self._work.acquire(blocking=False):
            raise UpdateError("正在检查或下载更新，请稍候")
        try:
            yield
        finally:
            self._work.release()

    def save_settings(self, settings: UpdateSettings) -> None:
        with self._exclusive():
            with self._lock:
                old, self._settings = self._settings, settings
                source_changed = (old.repo, old.include_prerelease) != (settings.repo, settings.include_prerelease)
                if source_changed:
                    self._releases, self._package, self._checked_at = [], None, None
                self._error = None
            write_json(self._settings_path, settings.model_dump())
            if source_changed:
                self._discard_pending()
            else:
                self._set_install_mode("auto" if self._auto_mode() else "hold")
        self._publish()

    def _auto_mode(self) -> bool:
        return self.settings.check_enabled and self.settings.auto_install

    def _discard_pending(self) -> None:
        if self._blocked is None:
            (self._folder / "pending.json").unlink(missing_ok=True)
            (self._folder / "pending.zip").unlink(missing_ok=True)

    def _withdraw_pending(self, offered: dict[str, str | None]) -> None:
        """Drop a download whose release was taken back, or lost or replaced its package."""
        pending = self._pending()
        if pending is None:
            return
        version = str(pending.get("version"))
        if offered.get(version) != pending.get("sha256"):
            logger.warning("Update %s was withdrawn; dropping the download", version)
            self._discard_pending()

    def _set_install_mode(self, mode: str) -> None:
        pending = self._pending()
        if pending is not None:
            write_json(self._folder / "pending.json", {**pending, "install": mode})

    def check(self) -> None:
        """Look for releases newer than the running version."""
        with self._exclusive():
            self._set(phase="checking", error=None)
            try:
                releases, package, offered = self._fetch_releases()
            except UpdateError as exc:
                self._set(phase="idle", error=str(exc))
                raise
            except Exception:
                self._set(phase="idle", error="检查更新时出错，详见运行日志")
                raise
            self._withdraw_pending(offered)
            self._set(phase="idle", releases=releases, package=package, checked_at=_now())

    def download(self) -> None:
        """Download and verify the newest release, ready for the next start."""
        with self._exclusive():
            with self._lock:
                package, blocked = self._package, self._blocked
            if blocked:
                raise UpdateError("当前的安装方式不支持自动安装更新")
            if package is None:
                raise UpdateError("没有可以下载的更新")
            if self._ready_version() == package["version"]:
                return
            self._set(phase="downloading", progress=0.0, error=None)
            try:
                self._download(package)
            except DownloadPostponed:
                self._set(phase="idle")
                raise
            except UpdateError as exc:
                self._set(phase="idle", error=str(exc))
                raise
            except Exception:
                self._set(phase="idle", error="下载更新时出错，详见运行日志")
                raise
            self._set(phase="idle", progress=1.0)

    def prepare_install(self) -> None:
        """Have the launcher install the downloaded update right after this server exits."""
        with self._exclusive():
            if self._ready_version() is None:
                raise UpdateError("更新尚未下载完成")
            self._set_install_mode("now")

    # ------------------------------------------------------------------
    # GitHub
    # ------------------------------------------------------------------

    def _client(self) -> httpx2.Client:
        settings = self.settings
        return httpx2.Client(
            transport=self._transport,
            proxy=settings.proxy_url if settings.proxy_mode == "proxy" and self._transport is None else None,
            follow_redirects=True,
            timeout=httpx2.Timeout(30.0, connect=10.0),
            headers={"User-Agent": "InkCraft-Updater"},
        )

    def _fetch_releases(self) -> tuple[list[dict[str, Any]], dict[str, Any] | None, dict[str, str | None]]:
        """Newer releases to show, the package of the newest, and each version offered with its SHA-256."""
        settings = self.settings
        try:
            with self._client() as client:
                response = client.get(
                    f"{API_ROOT}/repos/{settings.repo}/releases",
                    params={"per_page": 50},
                    headers={"Accept": "application/vnd.github+json"},
                )
                if response.status_code == 404:
                    raise UpdateError(f"找不到更新来源 {settings.repo}")
                if response.status_code in (403, 429):
                    raise UpdateError("GitHub 暂时限制了访问次数，请稍后再试")
                response.raise_for_status()
                raw = response.json()
        except (httpx2.HTTPError, ValueError) as exc:
            logger.info("Could not read releases: %s", exc)
            raise UpdateError("无法连接 GitHub 检查更新，请检查网络，或在下载源中选择并填写 HTTP 代理") from exc

        found = []
        for release in raw if isinstance(raw, list) else []:
            version = str(release.get("tag_name") or "").removeprefix("v")
            if release.get("draft") or not is_newer(version, self.current_version):
                continue
            is_pre = bool(release.get("prerelease")) or "-" in version
            if is_pre and not settings.include_prerelease:
                continue
            found.append((version_key(version), version, is_pre, release))
        found.sort(key=lambda item: item[0], reverse=True)
        releases = [
            {
                "version": version,
                "title": str(release.get("name") or version),
                "published_at": release.get("published_at"),
                "url": f"https://github.com/{settings.repo}/releases/tag/{release['tag_name']}",
                "prerelease": is_pre,
                "notes": str(release.get("body") or "").replace("\r\n", "\n").strip(),
            }
            for _, version, is_pre, release in found[:MAX_RELEASES_SHOWN]
        ]
        packages = {version: _package_of(version, release) for _, version, _, release in found}
        package = packages[found[0][1]] if found else None
        return releases, package, {v: p["sha256"] if p else None for v, p in packages.items()}

    def _download(self, package: dict[str, Any]) -> None:
        urls = _download_urls(self.settings, package["url"])
        self._folder.mkdir(parents=True, exist_ok=True)
        part = self._folder / "download.part"
        try:
            for index, url in enumerate(urls):
                try:
                    self._fetch_package(url, package, part, is_last=index == len(urls) - 1)
                    break
                except DownloadPostponed:
                    raise
                except (UpdateError, httpx2.HTTPError) as exc:
                    logger.warning("Update download from %s failed: %s", url, exc)
                    if index == len(urls) - 1:
                        if isinstance(exc, UpdateError):
                            raise
                        raise UpdateError("下载更新失败，请检查网络，或更换下载源") from exc
            try:
                with zipfile.ZipFile(part) as zf:
                    manifest = read_package(zf)
            except zipfile.BadZipFile as exc:
                raise UpdateError("更新包无法打开") from exc
            if manifest["version"] != package["version"]:
                raise UpdateError("更新包的版本与发布信息不一致")
            self._discard_pending()
            part.replace(self._folder / "pending.zip")
            write_json(
                self._folder / "pending.json",
                {
                    "version": package["version"],
                    "sha256": package["sha256"],
                    "install": "auto" if self._auto_mode() else "hold",
                    "db_path": str(self._db_path),
                },
            )
        finally:
            part.unlink(missing_ok=True)

    def _fetch_package(self, url: str, package: dict[str, Any], target: Path, *, is_last: bool) -> None:
        size, done, shown = package["size"], 0, 0.0
        deadline = time.monotonic() + SOURCE_TIMEOUT_S
        self._set(progress=0.0)
        with self._client() as client, client.stream("GET", url) as response, target.open("wb") as fh:
            response.raise_for_status()
            for chunk in response.iter_bytes(256 * 1024):
                if self._stop.is_set() or self._is_writing():
                    raise DownloadPostponed("正在书写，更新稍后再下载")
                if not is_last and time.monotonic() > deadline:
                    raise UpdateError("下载太慢，已换用其他线路")
                done += len(chunk)
                if done > size:
                    break
                fh.write(chunk)
                if done / size - shown >= 0.05:
                    shown = done / size
                    self._set(progress=round(shown, 2))
        if done != size or file_sha256(target) != package["sha256"]:
            raise UpdateError("下载的更新包与 GitHub 公布的校验值不一致，已丢弃")


def _download_urls(settings: UpdateSettings, url: str) -> list[str]:
    """Addresses to try in turn. A mirror takes the GitHub address appended to its own."""
    if settings.proxy_mode in ("direct", "proxy"):
        return [url]
    if settings.proxy_mode == "mirror":
        return [f"{settings.mirror_url.rstrip('/')}/{url}"]
    return [url, *(mirror + url for mirror in MIRRORS)]


def _package_of(version: str, release: dict[str, Any]) -> dict[str, Any] | None:
    """The bundle of a release, when it can be verified."""
    for asset in release.get("assets") or []:
        digest = str(asset.get("digest") or "")
        size = int(asset.get("size") or 0)
        if (
            asset.get("name") == ASSET_NAME
            and asset.get("state") == "uploaded"
            and digest.startswith("sha256:")
            and 0 < size <= MAX_PACKAGE_BYTES
        ):
            return {
                "version": version,
                "url": str(asset["browser_download_url"]),
                "size": size,
                "sha256": digest.removeprefix("sha256:"),
            }
    return None
