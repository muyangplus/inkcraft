"""Find, download and verify new releases while the server runs. Installing happens on restart.

What to install, and its SHA-256, is always read from api.github.com over TLS. The project's website
and the mirrors only ever deliver the bytes of the package, so they cannot slip in a different one.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
import logging
from pathlib import Path
import socket
import threading
import time
from typing import Any
from urllib.parse import urlsplit
import zipfile

import httpx2

from inkcraft import __version__
from inkcraft.api.schemas import UpdateSettings
from inkcraft.core.events import EventBus
from inkcraft.update import lines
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
from inkcraft.update.line_list import LineList

logger = logging.getLogger(__name__)

API_ROOT = "https://api.github.com"
FIRST_CHECK_DELAY_S = 60.0
WAKE_INTERVAL_S = 600.0
CHECK_INTERVAL_S = 24 * 3600.0
RETRY_INTERVAL_S = 6 * 3600.0
# The project's website only has the stable releases of this repository
SITE_REPO = "muyangplus/inkcraft"
SITE_URL = "https://www.muyangplus.top/dl/inkcraft/release/inkcraft-{version}-windows-portable.zip"
MAX_PACKAGE_BYTES = 512 * 1024**2
MAX_RELEASES_SHOWN = 10


class DownloadPostponed(UpdateError):
    """A writing job started; the download is repeated later."""


class LineTooSlow(UpdateError):
    """Another line is tried; this one is still good enough when no other works."""

    def __init__(self, bytes_per_second: float) -> None:
        super().__init__("下载太慢，已换用其他线路")
        self.bytes_per_second = bytes_per_second


def _now() -> datetime:
    return datetime.now(timezone.utc)


def check_urls(settings: UpdateSettings) -> None:
    """Raise when an address entered by hand is unusable."""
    if settings.mirror_url:
        _require_plain_url(settings.mirror_url, ("https",), "镜像地址")
    if settings.proxy_url:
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
        self._lines = LineList(data_dir / "update_lines.json")
        self._settings = self._load_settings()
        self._phase = "idle"
        self._progress = 0.0
        self._error: str | None = None
        self._checked_at: datetime | None = None
        self._releases: list[dict[str, Any]] = []
        self._package: dict[str, Any] | None = None
        # Only used under _work: the lines from fast to slow, for which lines and network that was
        # measured and until when it holds; and until when a line that failed is left alone
        self._ranking: tuple[float, tuple[str, frozenset[str]], list[str]] | None = None
        self._resting: dict[str, float] = {}

    # ------------------------------------------------------------------
    # State
    # ------------------------------------------------------------------

    def _load_settings(self) -> UpdateSettings:
        raw = read_json(self._settings_path)
        if raw is not None:
            try:
                if "proxy_mode" in raw:
                    raw = self._convert_settings(raw)
                return UpdateSettings.model_validate(raw)
            except ValueError:
                logger.warning("Ignoring invalid update settings in %s", self._settings_path)
        return UpdateSettings()

    def _convert_settings(self, raw: dict[str, Any]) -> dict[str, Any]:
        """Settings of 2.3.0 and earlier. Whoever had chosen how to reach GitHub keeps only that way."""
        raw = dict(raw)
        mode, mirror = raw.pop("proxy_mode"), str(raw.pop("mirror_url", "") or "https://gh-proxy.com/")
        proxy = raw.pop("proxy_url", "")
        if mode in ("direct", "proxy"):
            raw |= {"download_source": "github", "download_mirror": "direct"}
        if mode == "proxy":
            raw["proxy_url"] = proxy
        if mode == "mirror":
            code = (urlsplit(mirror).hostname or "") if urlsplit(mirror).path in ("", "/") else ""
            listed = code in {m["id"] for m in self._mirrors()}
            raw |= {"download_source": "github"}
            raw |= {"download_mirror": code} if listed else {"mirror_url": mirror}
        return raw

    def _mirrors(self) -> list[dict[str, str]]:
        """GitHub mirrors that can deliver a package."""
        github = [s for s in self._lines.current()["sources"] if s["id"] == "github"]
        return [
            {"id": m["id"], "name": m["name"]} for s in github for m in s["mirrors"] if "release" in m["urls"]
        ]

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
                "mirrors": self._mirrors(),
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
            if old.proxy_url != settings.proxy_url:
                self._resting, self._ranking = {}, None  # both tell about the network that was used before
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
                self._refresh_lines()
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

    def _client(self, timeout: float = 30.0) -> httpx2.Client:
        settings = self.settings
        return httpx2.Client(
            transport=self._transport,
            proxy=settings.proxy_url or None if self._transport is None else None,
            follow_redirects=True,
            event_hooks={"request": [_require_https]},
            timeout=httpx2.Timeout(timeout, connect=10.0),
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
            raise UpdateError("无法连接 GitHub 检查更新，请检查网络，或在设置中填写 HTTP 代理") from exc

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
        packages = {version: _package_of(version, is_pre, release) for _, version, is_pre, release in found}
        package = packages[found[0][1]] if found else None
        return releases, package, {v: p["sha256"] if p else None for v, p in packages.items()}

    def _download(self, package: dict[str, Any]) -> None:
        self._refresh_lines()
        found, probe = self._ways(package), self._lines.current()["probe"]
        chosen = len(found) == 1
        if not chosen:
            found = self._fastest_first(found, package["size"], probe)
        self._folder.mkdir(parents=True, exist_ok=True)
        part = self._folder / "download.part"
        part.unlink(missing_ok=True)
        try:
            waiting, slow = list(found), []
            while waiting:
                way = waiting.pop(0)
                try:
                    self._fetch_package(way["url"], package, part, probe if waiting else None)
                    break
                except DownloadPostponed:
                    raise
                except (UpdateError, httpx2.HTTPError) as exc:
                    logger.warning("Update download from %s failed: %s", way["id"], exc)
                    self._ranking = None  # measure again next time
                    self._resting[way["id"]] = time.monotonic() + probe["rest_minutes"] * 60
                    if isinstance(exc, LineTooSlow):
                        slow.append((exc.bytes_per_second, way))
                    if waiting:
                        continue
                    if slow:  # a slow line is better than none
                        waiting = [max(slow, key=lambda s: s[0])[1]]
                        slow.clear()
                        continue
                    if chosen:
                        raise UpdateError(f"从选定的线路（{way['name']}）下载失败，请把「下载来源」改回自动再试") from exc
                    if isinstance(exc, UpdateError):
                        raise
                    raise UpdateError("各条线路都下载失败，请检查网络后再试") from exc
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

    def _refresh_lines(self) -> None:
        """The website is not contacted for those who only download from GitHub or a mirror of their own."""
        settings = self.settings
        if settings.mirror_url or (settings.download_source, settings.download_mirror) == ("github", "direct"):
            return
        self._lines.refresh(self._client)

    def _ways(self, package: dict[str, Any]) -> list[dict[str, str]]:
        """The lines that the settings allow, in the order of the list."""
        settings, url = self.settings, package["url"]
        if settings.mirror_url:
            return [{"id": "custom", "name": "自己填写的镜像", "url": f"{settings.mirror_url.rstrip('/')}/{url}"}]
        urls = {"github": url}
        if settings.repo.lower() == SITE_REPO and not package["prerelease"]:
            urls["site"] = SITE_URL.format(version=package["version"])
        elif settings.download_source == "site":
            raise UpdateError("官网只有官方仓库的正式版，请把「下载来源」改回自动再试")
        found = lines.ways(self._lines.current(), urls)
        try:
            return lines.choose(found, settings.download_source, settings.download_mirror)
        except LookupError as exc:
            raise UpdateError("选定的镜像已不在线路清单中，请把「下载来源」或「镜像」改回自动再试") from exc

    def _fastest_first(
        self, found: list[dict[str, str]], size: int, probe: dict[str, int]
    ) -> list[dict[str, str]]:
        now = time.monotonic()
        found = [w for w in found if self._resting.get(w["id"], 0.0) <= now] or found
        by_id = {w["id"]: w for w in found}
        key = (_local_address(), frozenset(by_id))
        if self._ranking and now < self._ranking[0] and self._ranking[1] == key:
            return [by_id[i] for i in self._ranking[2]]
        ranked = lines.fastest(found, size, probe, self._speed)
        logger.info("Download lines, fastest first: %s", ", ".join(w["id"] for w in ranked))
        self._ranking = (now + probe["ttl_hours"] * 3600, key, [w["id"] for w in ranked])
        return ranked

    def _speed(self, url: str, size: int, probe: dict[str, int], _many: int = 1) -> float:
        """Bytes per second for the first part of the package, 0 when it cannot be had there.

        Like lines.speed, but with the proxy of the settings, and it stops when writing starts. A line
        that does not finish in time counts with what it delivered. Downloads use a single connection.
        """
        wanted, start, received = min(probe["bytes"], size), time.monotonic(), 0
        limit = probe["timeout_ms"] / 1000
        headers = {"Range": f"bytes=0-{wanted - 1}", "Accept-Encoding": "identity"}
        try:
            with self._client(limit) as client, client.stream("GET", url, headers=headers) as response:
                response.raise_for_status()
                if _total_size(response) != size:  # most likely an error page
                    return 0.0
                # A line may ignore the range and send everything, so stop reading by count
                for chunk in response.iter_bytes(4 * 1024):
                    received += len(chunk)
                    if self._stop.is_set() or self._is_writing():
                        return 0.0
                    if received >= wanted or time.monotonic() - start >= limit:
                        return received / max(time.monotonic() - start, 0.001)
        except httpx2.ReadTimeout:
            return received / max(time.monotonic() - start, 0.001)
        except httpx2.HTTPError as exc:
            logger.info("Download line %s is not available: %s", urlsplit(url).hostname, exc)
        return 0.0

    def _fetch_package(
        self, url: str, package: dict[str, Any], target: Path, probe: dict[str, int] | None
    ) -> None:
        """Download into ``target``, continuing what another line left there.

        With ``probe``, a line slower than it allows is given up; without, there is no other to turn to.
        """
        size = package["size"]
        done = target.stat().st_size if target.exists() else 0
        continued = 0 < done < size
        headers = {"Accept-Encoding": "identity"} | ({"Range": f"bytes={done}-"} if continued else {})
        with (
            self._client(float(probe["slow_seconds"]) if probe else 30.0) as client,
            client.stream("GET", url, headers=headers) as response,
        ):
            response.raise_for_status()
            if _total_size(response) not in (size, None):
                raise UpdateError("下载到的文件大小与 GitHub 公布的不一致")
            if response.status_code != 206:
                done, continued = 0, False
            elif not response.headers.get("content-range", "").startswith(f"bytes {done}-"):
                raise UpdateError("下载线路没有从断开的地方接着发送")
            shown = done / size
            self._set(progress=round(shown, 2))
            since, done_then = time.monotonic(), done
            with target.open("ab" if continued else "wb") as fh:
                for chunk in response.iter_bytes(32 * 1024):
                    if self._stop.is_set() or self._is_writing():
                        raise DownloadPostponed("正在书写，更新稍后再下载")
                    done += len(chunk)
                    if done > size:
                        break
                    fh.write(chunk)
                    elapsed = time.monotonic() - since
                    if probe and elapsed >= probe["slow_seconds"]:
                        speed = (done - done_then) / elapsed
                        if speed < probe["min_bytes_per_second"] and done < size:
                            raise LineTooSlow(speed)
                        since, done_then = time.monotonic(), done
                    if done / size - shown >= 0.05:
                        shown = done / size
                        self._set(progress=round(shown, 2))
        if done == size and file_sha256(target) == package["sha256"]:
            return
        target.unlink()
        if continued:  # the part from the other line may be the bad one
            self._fetch_package(url, package, target, probe)
            return
        raise UpdateError("下载的更新包与 GitHub 公布的校验值不一致，已丢弃")


def _require_https(request: httpx2.Request) -> None:
    if request.url.scheme != "https":
        raise httpx2.UnsupportedProtocol("redirected to an address without https", request=request)


def _total_size(response: httpx2.Response) -> int | None:
    """Size of the whole file, as far as the server tells."""
    if response.status_code == 206:
        told = response.headers.get("content-range", "").rpartition("/")[2]
    else:
        told = response.headers.get("content-length", "")
    return int(told) if told.isascii() and told.isdigit() else None


def _local_address() -> str:
    """Changes with the network. Nothing is sent: connecting a UDP socket only picks the route."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("192.0.2.1", 9))
            return str(sock.getsockname()[0])
    except OSError:
        return ""


def _package_of(version: str, prerelease: bool, release: dict[str, Any]) -> dict[str, Any] | None:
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
                "prerelease": prerelease,
                "url": str(asset["browser_download_url"]),
                "size": size,
                "sha256": digest.removeprefix("sha256:"),
            }
    return None
