"""Checking, downloading and handing an update to the launcher, against a fake GitHub."""

from __future__ import annotations

from collections.abc import Iterator
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
import zipfile

from fastapi.testclient import TestClient
import httpx2
import pytest

from inkcraft import __version__
from inkcraft.api.app import create_app
from inkcraft.config import Settings
from inkcraft.update import service
from inkcraft.update.bundle import (
    ASSET_NAME,
    BUNDLE_PREFIX,
    LAUNCHER_ENV,
    MANIFEST_NAME,
    read_json,
    staging_dir,
)

DOWNLOAD = f"https://github.com/muyangplus/inkcraft/releases/download/v9.1.0/{ASSET_NAME}"
MIRROR = "https://mirror.example/"


def _package(path: Path) -> bytes:
    manifest = {"version": "9.1.0", "files": {"a.txt": hashlib.sha256(b"a").hexdigest()}}
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr(BUNDLE_PREFIX + "a.txt", "a")
        zf.writestr(BUNDLE_PREFIX + MANIFEST_NAME, json.dumps(manifest))
    return path.read_bytes()


class FakeGitHub:
    def __init__(self, package: bytes) -> None:
        self.package = package
        self.served: dict[str, bytes] = {DOWNLOAD: package}
        self.requests: list[str] = []
        self.offline = False
        asset = {
            "name": ASSET_NAME,
            "state": "uploaded",
            "size": len(package),
            "digest": f"sha256:{hashlib.sha256(package).hexdigest()}",
            "browser_download_url": DOWNLOAD,
        }
        self.releases = [
            {"tag_name": "v9.2.0", "prerelease": True, "body": "beta", "assets": []},
            {"tag_name": "v9.0.0", "body": "### 新增\r\n\r\n- 甲", "assets": []},
            {"tag_name": "v9.1.0", "name": "InkCraft 9.1.0", "body": "- 乙", "assets": [asset]},
            {"tag_name": "v9.3.0", "draft": True, "assets": []},
            {"tag_name": f"v{__version__}", "assets": []},
        ]

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        url = str(request.url)
        self.requests.append(url)
        if self.offline:
            raise httpx2.ConnectError("offline")
        if url.startswith("https://api.github.com/repos/"):
            return httpx2.Response(200, json=self.releases)
        if url in self.served:
            return httpx2.Response(200, content=self.served[url])
        return httpx2.Response(502)


@pytest.fixture
def github(tmp_path: Path) -> FakeGitHub:
    return FakeGitHub(_package(tmp_path / "p.zip"))


@pytest.fixture
def root(tmp_path: Path) -> Path:
    root = tmp_path / "root"
    root.mkdir()
    (root / MANIFEST_NAME).write_text(json.dumps({"version": __version__, "files": {"x": "0"}}))
    return root


@pytest.fixture
def client(root: Path, github: FakeGitHub, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv(LAUNCHER_ENV, "1")
    app = create_app(Settings(root_dir=root))
    with TestClient(app, client=("127.0.0.1", 5000)) as c:
        app.state.ctx.updates._transport = httpx2.MockTransport(github)
        yield c


def _put(client: TestClient, **changes: object) -> None:
    settings = client.get("/api/v1/updates").json()["settings"]
    response = client.put("/api/v1/updates/settings", json={**settings, **changes})
    assert response.status_code == 200, response.text


def _pending(root: Path) -> dict[str, object] | None:
    return read_json(staging_dir(root) / "pending.json")


def test_defaults_are_on(client: TestClient) -> None:
    status = client.get("/api/v1/updates").json()
    assert status["settings"]["check_enabled"] is True
    assert status["settings"]["auto_install"] is True
    assert status["install_blocked"] is None


def test_check_lists_the_notes_of_every_newer_version(client: TestClient) -> None:
    status = client.post("/api/v1/updates/check").json()
    assert [r["version"] for r in status["releases"]] == ["9.1.0", "9.0.0"]
    assert status["releases"][1]["notes"] == "### 新增\n\n- 甲"
    assert status["latest_version"] == "9.1.0" and status["has_package"]

    _put(client, include_prerelease=True)
    status = client.post("/api/v1/updates/check").json()
    assert status["latest_version"] == "9.2.0"
    assert not status["has_package"]


def test_download_then_restart(client: TestClient, root: Path) -> None:
    restarts: list[bool] = []
    client.post("/api/v1/updates/check")
    assert client.post("/api/v1/updates/install").json()["error"]["code"] == "RESTART_UNAVAILABLE"
    client.app.state.request_restart = lambda: restarts.append(True)  # type: ignore[attr-defined]
    assert client.post("/api/v1/updates/install").status_code == 409  # not downloaded yet

    assert client.post("/api/v1/updates/download").json()["ready_version"] == "9.1.0"
    pending = _pending(root)
    assert pending is not None and pending["install"] == "auto"
    assert client.get("/api/v1/updates").json()["waits_for_job"] is False

    client.post("/api/v1/machine/connect", json={"port": "MOCK", "mock": True}).raise_for_status()
    assert client.post("/api/v1/updates/install").json()["error"]["code"] == "MACHINE_CONNECTED"
    client.post("/api/v1/machine/disconnect").raise_for_status()
    assert not restarts

    assert client.post("/api/v1/updates/install").status_code == 202
    assert restarts == [True]
    pending = _pending(root)
    assert pending is not None and pending["install"] == "now"


def test_switching_off_automatic_updates_holds_a_finished_download(client: TestClient, root: Path) -> None:
    client.post("/api/v1/updates/check")
    client.post("/api/v1/updates/download")
    _put(client, auto_install=False)
    pending = _pending(root)
    assert pending is not None and pending["install"] == "hold"
    _put(client, repo="someone/fork")
    assert _pending(root) is None


def test_mirror_delivers_only_what_github_vouches_for(client: TestClient, github: FakeGitHub) -> None:
    _put(client, proxy_mode="mirror", mirror_url=MIRROR)
    github.served[MIRROR + DOWNLOAD] = b"x" * len(github.package)
    del github.served[DOWNLOAD]
    client.post("/api/v1/updates/check")
    assert not any(u.startswith(MIRROR) for u in github.requests)
    client.post("/api/v1/updates/download")
    assert client.get("/api/v1/updates").json()["ready_version"] is None

    github.served[MIRROR + DOWNLOAD] = github.package
    assert client.post("/api/v1/updates/download").json()["ready_version"] == "9.1.0"


def test_automatic_route_tries_github_first_then_the_mirrors(client: TestClient, github: FakeGitHub) -> None:
    del github.served[DOWNLOAD]
    github.served["https://ghfast.top/" + DOWNLOAD] = github.package
    client.post("/api/v1/updates/check")
    assert client.post("/api/v1/updates/download").json()["ready_version"] == "9.1.0"
    assert github.requests[1:] == [
        prefix + DOWNLOAD
        for prefix in ("", *service.MIRRORS)
    ]


@pytest.mark.parametrize(("mode", "prefix"), [("direct", ""), ("mirror", MIRROR)])
def test_other_routes_use_a_single_source(
    client: TestClient, github: FakeGitHub, mode: str, prefix: str
) -> None:
    _put(client, proxy_mode=mode, mirror_url=MIRROR)
    github.served.clear()
    client.post("/api/v1/updates/check")
    assert client.post("/api/v1/updates/download").status_code == 409
    assert github.requests[1:] == [prefix + DOWNLOAD]


def test_slow_source_is_given_up_for_the_next(
    client: TestClient, github: FakeGitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(service, "SOURCE_TIMEOUT_S", -1.0)
    client.post("/api/v1/updates/check")
    assert client.post("/api/v1/updates/download").status_code == 409  # only the last has no limit
    assert len(github.requests) == 6
    github.served["https://ghfast.top/" + DOWNLOAD] = github.package
    assert client.post("/api/v1/updates/download").json()["ready_version"] == "9.1.0"


@pytest.mark.parametrize("change", ["removed", "replaced", "without package", "replaced, newer exists"])
def test_withdrawn_release_is_not_installed(
    client: TestClient, root: Path, github: FakeGitHub, change: str
) -> None:
    client.post("/api/v1/updates/check")
    client.post("/api/v1/updates/download")
    assert client.post("/api/v1/updates/check").json()["ready_version"] == "9.1.0"
    if change == "removed":
        github.releases = [r for r in github.releases if r["tag_name"] != "v9.1.0"]
    elif change == "without package":
        github.releases[2]["assets"] = []
    else:
        github.releases[2]["assets"][0]["digest"] = "sha256:" + "0" * 64  # type: ignore[index]
        if "newer" in change:
            github.releases.append({"tag_name": "v9.1.1", "assets": []})
    assert client.post("/api/v1/updates/check").json()["ready_version"] is None
    assert _pending(root) is None


def test_changelog_of_the_running_version(client: TestClient, root: Path) -> None:
    (root / "CHANGELOG.md").write_text(
        "# 更新日志\n\n## 未发布\n\n- 未来\n\n## 99.0.0（2030-01-01）\n\n- 更新的\n\n"
        f"## {__version__}（2026-12-22）\n\n### 新增\n\n- 甲\n\n## 1.0.0\n\n- 旧\n",
        encoding="utf-8",
    )
    body = client.get("/api/v1/updates/changelog").json()
    assert [r["version"] for r in body["releases"]] == [__version__, "1.0.0"]
    assert body["releases"][0] == {
        "version": __version__, "published_at": "2026-12-22", "prerelease": False, "notes": "### 新增\n\n- 甲"
    }
    since = client.get("/api/v1/updates/changelog", params={"since": "1.0.0"}).json()
    assert [r["version"] for r in since["releases"]] == [__version__]


def test_download_stops_when_writing_starts(
    client: TestClient, root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    updates = client.app.state.ctx.updates  # type: ignore[attr-defined]
    client.post("/api/v1/updates/check")
    monkeypatch.setattr(updates, "_is_writing", lambda: True)
    assert client.post("/api/v1/updates/download").status_code == 409
    status = client.get("/api/v1/updates").json()
    assert status["phase"] == "idle" and status["error"] is None and status["ready_version"] is None
    assert not (staging_dir(root) / "download.part").exists()


def test_failed_version_is_not_retried_automatically(client: TestClient, root: Path) -> None:
    updates = client.app.state.ctx.updates  # type: ignore[attr-defined]
    client.post("/api/v1/updates/check")
    assert updates._wants_auto_download()
    staging_dir(root).mkdir(parents=True, exist_ok=True)
    (staging_dir(root) / "result.json").write_text(
        json.dumps({"version": "9.1.0", "ok": False, "message": "x", "finished_at": "t"})
    )
    assert not updates._wants_auto_download()


def test_offline_check_reports_a_readable_error(client: TestClient, github: FakeGitHub) -> None:
    github.offline = True
    response = client.post("/api/v1/updates/check")
    assert response.status_code == 409
    assert "无法连接 GitHub" in response.json()["error"]["message"]
    assert "无法连接 GitHub" in client.get("/api/v1/updates").json()["error"]


@pytest.mark.parametrize(
    "changes",
    [
        {"repo": "https://github.com/a/b"},
        {"repo": "a/.."},
        {"proxy_mode": "mirror", "mirror_url": "http://mirror.example/"},
        {"proxy_mode": "proxy", "proxy_url": "127.0.0.1:7890"},
        {"proxy_mode": "proxy", "proxy_url": "http://user:secret@127.0.0.1:7890"},
    ],
)
def test_bad_settings_are_refused(client: TestClient, changes: dict[str, object]) -> None:
    settings = client.get("/api/v1/updates").json()["settings"]
    assert client.put("/api/v1/updates/settings", json={**settings, **changes}).status_code == 422


def test_other_computers_cannot_manage_updates(root: Path) -> None:
    with TestClient(create_app(Settings(root_dir=root)), client=("192.168.1.9", 5000)) as remote:
        status = remote.get("/api/v1/updates")
        assert status.status_code == 200
        settings = status.json()["settings"]
        assert remote.put("/api/v1/updates/settings", json=settings).status_code == 403
        for action in ("check", "download", "install"):
            assert remote.post(f"/api/v1/updates/{action}").status_code == 403


def test_source_checkout_only_gets_notified(tmp_path: Path, github: FakeGitHub) -> None:
    app = create_app(Settings(data_dir=tmp_path / "data", fonts_dir=tmp_path / "fonts"))
    with TestClient(app, client=("127.0.0.1", 5000)) as c:
        app.state.ctx.updates._transport = httpx2.MockTransport(github)
        status = c.post("/api/v1/updates/check").json()
        assert status["install_blocked"] == "source"
        assert status["latest_version"] == "9.1.0"
        assert c.post("/api/v1/updates/download").status_code == 409


def test_failed_automatic_download_is_repeated_after_the_retry_interval(
    client: TestClient, github: FakeGitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    updates = client.app.state.ctx.updates  # type: ignore[attr-defined]
    now = [0.0]
    monkeypatch.setattr(service, "time", SimpleNamespace(monotonic=lambda: now[0]))

    class Clock:
        """Stands in for the stop event: every wait passes at once, until the time is over."""

        def __init__(self, hours: float) -> None:
            self.end = hours * 3600

        def wait(self, delay: float) -> bool:
            now[0] += delay
            return now[0] > self.end

        def is_set(self) -> bool:
            return False

        def set(self) -> None:
            """Called when the server stops."""

    del github.served[DOWNLOAD]
    updates._stop = Clock(hours=1)
    updates._run()
    assert updates.status()["error"]
    github.served[DOWNLOAD] = github.package
    updates._stop = Clock(hours=8)
    before = now[0]
    updates._run()
    assert before < 2 * 3600
    assert updates.status()["ready_version"] == "9.1.0"
