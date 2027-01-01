"""Checking, downloading and handing an update to the launcher, against a fake GitHub."""

from __future__ import annotations

from collections.abc import Iterator
import hashlib
import json
import os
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
from inkcraft.update.line_list import LIST_URL, LineList

DOWNLOAD = f"https://github.com/muyangplus/inkcraft/releases/download/v9.1.0/{ASSET_NAME}"
MIRROR = "https://mirror.example/"
LISTED = ("https://a.example.cn/", "https://b.example.cn/")  # mirrors in the served list
SITE = "https://www.muyangplus.top/dl/inkcraft/release/inkcraft-9.1.0-windows-portable.zip"


LINES = {
    "schema": 1,
    "version": 7,
    "sources": [
        {"id": "site", "name": "官网", "bases": {"file": "https://www.muyangplus.top/dl/"}},
        {
            "id": "github",
            "name": "GitHub",
            "bases": {"release": "https://github.com/"},
            "mirrors": [
                {"id": m.split("/")[2], "name": m.split("/")[2], "urls": {"release": m + "{url}"}} for m in LISTED
            ],
        },
    ],
}


def _package(path: Path) -> bytes:
    manifest = {"version": "9.1.0", "files": {"a.txt": hashlib.sha256(b"a").hexdigest()}}
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr(BUNDLE_PREFIX + "a.txt", "a")
        zf.writestr(BUNDLE_PREFIX + "large.bin", os.urandom(400_000))  # more than is measured
        zf.writestr(BUNDLE_PREFIX + MANIFEST_NAME, json.dumps(manifest))
    return path.read_bytes()


class FakeGitHub:
    def __init__(self, package: bytes) -> None:
        self.package = package
        self.served: dict[str, bytes] = {DOWNLOAD: package}
        self.requests: list[str] = []  # without those that only measure the speed
        self.ranges: list[str | None] = []  # of the requests
        self.probes: list[str] = []
        self.list: httpx2.Response | None = httpx2.Response(200, json=LINES)
        self.list_requests: list[httpx2.Request] = []
        self.cut: dict[str, int] = {}  # address -> bytes after which it breaks off
        self.status = 502  # for whatever is not served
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
        wanted = request.headers.get("range")
        if url == LIST_URL:
            self.list_requests.append(request)
            if self.offline or self.list is None:
                raise httpx2.ConnectError("offline")
            return self.list
        if wanted and wanted.startswith("bytes=0-"):
            self.probes.append(url)
        else:
            self.requests.append(url)
            self.ranges.append(wanted)
        if self.offline:
            raise httpx2.ConnectError("offline")
        if url.startswith("https://api.github.com/repos/"):
            return httpx2.Response(200, json=self.releases)
        if url in self.served:
            return self._serve(self.served[url], wanted, self.cut.get(url))
        return httpx2.Response(self.status)

    @staticmethod
    def _serve(body: bytes, wanted: str | None, cut: int | None) -> httpx2.Response:
        size, start = len(body), 0
        headers = {}
        if wanted:
            first, _, last = wanted.removeprefix("bytes=").partition("-")
            start, end = int(first), min(int(last or size - 1), size - 1)
            body = body[start : end + 1]
            headers["Content-Range"] = f"bytes {start}-{end}/{size}"
        headers["Content-Length"] = str(len(body))

        def send() -> Iterator[bytes]:
            yield body[:cut]
            if cut is not None:
                raise httpx2.ReadError("connection lost")

        return httpx2.Response(206 if wanted else 200, headers=headers, content=send())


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
    _put(client, mirror_url=MIRROR)
    github.served[MIRROR + DOWNLOAD] = b"x" * len(github.package)
    del github.served[DOWNLOAD]
    client.post("/api/v1/updates/check")
    assert not any(u.startswith(MIRROR) for u in github.requests)
    client.post("/api/v1/updates/download")
    assert client.get("/api/v1/updates").json()["ready_version"] is None

    github.served[MIRROR + DOWNLOAD] = github.package
    assert client.post("/api/v1/updates/download").json()["ready_version"] == "9.1.0"


def _speeds(monkeypatch: pytest.MonkeyPatch, **speeds: float) -> list[str]:
    """Have the lines at these hosts measure so many bytes per second, others none; returns what was measured."""
    measured: list[str] = []

    def speed(_self: object, url: str, _size: int, _probe: object, _many: int) -> float:
        measured.append(url)
        return speeds.get(url.split("/")[2].replace(".", "_"), 0.0)

    monkeypatch.setattr(service.UpdateService, "_speed", speed)
    return measured


def _download_all_failing(client: TestClient, github: FakeGitHub) -> tuple[list[str], str]:
    """Addresses tried in turn while nothing is served, and the message at the end."""
    github.served.clear()
    client.post("/api/v1/updates/check")
    github.requests.clear()
    response = client.post("/api/v1/updates/download")
    assert response.status_code == 409
    return github.requests, response.json()["error"]["message"]


def test_automatic_download_starts_with_the_fastest(
    client: TestClient, github: FakeGitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    measured = _speeds(monkeypatch, b_example_cn=9e6, github_com=1e6)
    tried, message = _download_all_failing(client, github)
    assert tried == [LISTED[1] + DOWNLOAD, DOWNLOAD, SITE, LISTED[0] + DOWNLOAD]
    assert sorted(measured) == sorted([SITE, DOWNLOAD, *(m + DOWNLOAD for m in LISTED)])
    assert "各条线路都下载失败" in message


def test_speeds_are_remembered_until_a_line_fails(
    client: TestClient, github: FakeGitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    updates = client.app.state.ctx.updates  # type: ignore[attr-defined]
    measured = _speeds(monkeypatch, www_muyangplus_top=9e6, github_com=1e6)
    github.served[SITE] = github.package

    def download() -> None:
        assert client.post("/api/v1/updates/download").json()["ready_version"] == "9.1.0"
        updates._discard_pending()

    client.post("/api/v1/updates/check")
    download()
    download()
    assert len(measured) == 4
    del github.served[SITE]
    download()  # from GitHub
    download()
    assert len(measured) == 7
    assert SITE not in measured[4:]  # left alone for a while


def test_a_line_that_failed_gets_another_chance_with_another_proxy(
    client: TestClient, github: FakeGitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    measured = _speeds(monkeypatch, www_muyangplus_top=9e6, github_com=1e6)  # the website does not serve it
    client.post("/api/v1/updates/check")
    for proxy in ("", "http://127.0.0.1:7890"):
        _put(client, proxy_url=proxy)
        measured.clear()
        client.post("/api/v1/updates/download").raise_for_status()
        client.app.state.ctx.updates._discard_pending()  # type: ignore[attr-defined]
        assert SITE in measured


def test_another_network_is_measured_again(
    client: TestClient, github: FakeGitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    measured = _speeds(monkeypatch, github_com=1e6)
    client.post("/api/v1/updates/check")
    for address in ("10.0.0.2", "192.168.1.2"):
        monkeypatch.setattr(service, "_local_address", lambda address=address: address)
        client.post("/api/v1/updates/download").raise_for_status()
        client.app.state.ctx.updates._discard_pending()  # type: ignore[attr-defined]
    assert len(measured) == 8


@pytest.mark.parametrize("status", [404, 429])
def test_automatic_download_moves_on_when_the_website_cannot_serve(
    client: TestClient, github: FakeGitHub, monkeypatch: pytest.MonkeyPatch, status: int
) -> None:
    _speeds(monkeypatch, www_muyangplus_top=9e6, github_com=1e6)
    github.status = status
    client.post("/api/v1/updates/check")
    assert client.post("/api/v1/updates/download").json()["ready_version"] == "9.1.0"
    assert github.requests[1:] == [SITE, DOWNLOAD]


@pytest.mark.parametrize("bad_part", [False, True])
def test_next_line_continues_where_the_last_broke_off(
    client: TestClient, github: FakeGitHub, monkeypatch: pytest.MonkeyPatch, bad_part: bool
) -> None:
    _speeds(monkeypatch, www_muyangplus_top=9e6, github_com=1e6)
    github.served[SITE] = b"x" * len(github.package) if bad_part else github.package
    github.cut[SITE] = 200_000
    client.post("/api/v1/updates/check")
    assert client.post("/api/v1/updates/download").json()["ready_version"] == "9.1.0"
    # A bad part is only noticed at the end, and then everything is fetched again
    assert github.requests[1:] == [SITE, DOWNLOAD] + [DOWNLOAD] * bad_part
    done = github.ranges[2]
    assert done is not None and 0 < int(done.removeprefix("bytes=").rstrip("-")) <= 200_000
    assert github.ranges[3:] == [None] * bad_part


@pytest.mark.parametrize(
    ("changes", "url"),
    [
        ({"download_source": "site"}, SITE),
        ({"download_source": "site", "download_mirror": "a.example.cn"}, SITE),
        ({"download_source": "github", "download_mirror": "direct"}, DOWNLOAD),
        ({"download_source": "github", "download_mirror": "a.example.cn"}, LISTED[0] + DOWNLOAD),
        ({"mirror_url": MIRROR}, MIRROR + DOWNLOAD),
    ],
)
def test_chosen_line_is_the_only_one(
    client: TestClient, github: FakeGitHub, changes: dict[str, str], url: str
) -> None:
    _put(client, **changes)
    tried, message = _download_all_failing(client, github)
    assert tried == [url]
    assert "改回自动" in message
    assert not github.probes  # nothing to compare


def test_chosen_mirror_that_left_the_list_is_reported(client: TestClient, github: FakeGitHub) -> None:
    _put(client, download_source="github", download_mirror="gone.example.cn")
    tried, message = _download_all_failing(client, github)
    assert not tried and "不在线路清单中" in message


@pytest.mark.parametrize("change", ["prerelease", "other repository"])
def test_website_is_only_asked_for_official_stable_releases(
    client: TestClient, github: FakeGitHub, change: str
) -> None:
    if change == "prerelease":
        github.releases = [{**github.releases[2], "prerelease": True}]
        _put(client, include_prerelease=True)
    else:
        _put(client, repo="someone/fork")
    tried, _ = _download_all_failing(client, github)
    assert tried and SITE not in tried and SITE not in github.probes
    _put(client, download_source="site")
    tried, message = _download_all_failing(client, github)
    assert not tried and "官网只有" in message


def test_speed_counts_only_the_real_package(client: TestClient, github: FakeGitHub) -> None:
    updates = client.app.state.ctx.updates  # type: ignore[attr-defined]
    size, probe = len(github.package), updates._lines.current()["probe"]
    assert updates._speed(DOWNLOAD, size, probe) > 0
    github.served[MIRROR] = b"<html>" + b" " * size
    assert updates._speed(MIRROR, size, probe) == 0  # an error page sent as if it was the file
    assert updates._speed(SITE, size, probe) == 0
    github.offline = True
    assert updates._speed(DOWNLOAD, size, probe) == 0


def test_slow_line_is_given_up_for_the_next(
    client: TestClient, github: FakeGitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    ticks = iter(range(0, 10**9, 20))  # every look at the clock is 20 seconds later
    _speeds(monkeypatch, www_muyangplus_top=9e6, github_com=1e6)
    github.served = {SITE: github.package, LISTED[1] + DOWNLOAD: github.package}
    client.post("/api/v1/updates/check")
    monkeypatch.setattr(service, "time", SimpleNamespace(monotonic=lambda: float(next(ticks))))
    assert client.post("/api/v1/updates/download").json()["ready_version"] == "9.1.0"  # the last has no limit
    assert github.requests[1:] == [SITE, DOWNLOAD, *(m + DOWNLOAD for m in LISTED)]


def test_slow_line_is_used_again_when_no_other_works(
    client: TestClient, github: FakeGitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    ticks = iter(range(0, 10**9, 20))
    _speeds(monkeypatch, www_muyangplus_top=9e6, github_com=1e6)
    github.served = {SITE: github.package}
    client.post("/api/v1/updates/check")
    monkeypatch.setattr(service, "time", SimpleNamespace(monotonic=lambda: float(next(ticks))))
    assert client.post("/api/v1/updates/download").json()["ready_version"] == "9.1.0"
    assert github.requests[1:] == [SITE, DOWNLOAD, *(m + DOWNLOAD for m in LISTED), SITE]


def test_line_too_slow_to_finish_the_measurement_still_counts(
    client: TestClient, github: FakeGitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    updates = client.app.state.ctx.updates  # type: ignore[attr-defined]
    size, probe = len(github.package), updates._lines.current()["probe"]
    ticks = iter(range(0, 10**9, 3))
    monkeypatch.setattr(service, "time", SimpleNamespace(monotonic=lambda: float(next(ticks))))
    assert 0 < updates._speed(DOWNLOAD, size, probe) < probe["bytes"] / 5


def test_redirects_must_stay_on_https(client: TestClient, github: FakeGitHub) -> None:
    updates = client.app.state.ctx.updates  # type: ignore[attr-defined]
    updates._transport = httpx2.MockTransport(
        lambda _: httpx2.Response(302, headers={"Location": "http://plain.example/x"})
    )
    with pytest.raises(httpx2.UnsupportedProtocol), updates._client() as c:
        c.get(DOWNLOAD)


def test_list_is_fetched_kept_and_not_fetched_again_soon(
    client: TestClient, root: Path, github: FakeGitHub
) -> None:
    updates = client.app.state.ctx.updates  # type: ignore[attr-defined]
    assert "a.example.cn" not in [m["id"] for m in client.get("/api/v1/updates").json()["mirrors"]]
    github.list = httpx2.Response(200, json=LINES, headers={"ETag": '"7"'})
    status = client.post("/api/v1/updates/check").json()
    assert [m["id"] for m in status["mirrors"]] == ["a.example.cn", "b.example.cn"]
    client.post("/api/v1/updates/check")
    assert len(github.list_requests) == 1

    kept = LineList(updates._lines._store)  # as after a restart
    assert kept.current()["version"] == 7
    github.list = httpx2.Response(304)
    kept.refresh(updates._client)
    assert github.list_requests[-1].headers["if-none-match"] == '"7"'
    assert kept.current()["version"] == 7


@pytest.mark.parametrize(
    "answer",
    [
        None,
        httpx2.Response(404),
        httpx2.Response(200, text="<html>"),
        httpx2.Response(200, content=b"\xff\xfe"),
        httpx2.Response(200, text=" " * 70_000 + json.dumps(LINES)),
        httpx2.Response(200, json={**LINES, "schema": 2}),
    ],
    ids=["offline", "404", "page", "not text", "too large", "newer format"],
)
def test_unusable_list_leaves_the_built_in_one(
    client: TestClient, github: FakeGitHub, answer: httpx2.Response | None
) -> None:
    before = client.get("/api/v1/updates").json()["mirrors"]
    github.list = answer
    status = client.post("/api/v1/updates/check").json()
    assert status["mirrors"] == before and status["latest_version"] == "9.1.0"


@pytest.mark.parametrize(
    "changes", [{"download_source": "github", "download_mirror": "direct"}, {"mirror_url": MIRROR}]
)
def test_website_is_not_contacted_when_it_is_not_needed(
    client: TestClient, github: FakeGitHub, changes: dict[str, str]
) -> None:
    _put(client, **changes)
    github.served[MIRROR + DOWNLOAD] = github.package
    client.post("/api/v1/updates/check")
    assert client.post("/api/v1/updates/download").json()["ready_version"] == "9.1.0"
    assert not github.list_requests and SITE not in github.requests


GITHUB = {"download_source": "github"}
OLD_DEFAULT = "https://gh-proxy.com/"


@pytest.mark.parametrize(
    ("saved", "expected"),
    [
        ({"proxy_mode": "auto", "mirror_url": OLD_DEFAULT}, {"download_source": "auto"}),
        ({"proxy_mode": "direct", "mirror_url": OLD_DEFAULT}, {**GITHUB, "download_mirror": "direct"}),
        ({"proxy_mode": "mirror", "mirror_url": OLD_DEFAULT}, {**GITHUB, "download_mirror": "gh-proxy.com"}),
        ({"proxy_mode": "mirror"}, {**GITHUB, "download_mirror": "gh-proxy.com"}),
        # Offered by 2.3.0 but no longer in the list: kept as an address of one's own
        (
            {"proxy_mode": "mirror", "mirror_url": "https://github.ednovas.xyz/"},
            {**GITHUB, "download_mirror": "auto", "mirror_url": "https://github.ednovas.xyz/"},
        ),
        ({"proxy_mode": "mirror", "mirror_url": MIRROR}, {**GITHUB, "mirror_url": MIRROR}),
        (
            {"proxy_mode": "proxy", "mirror_url": OLD_DEFAULT, "proxy_url": "http://127.0.0.1:7890"},
            {**GITHUB, "download_mirror": "direct", "proxy_url": "http://127.0.0.1:7890"},
        ),
        ({"proxy_mode": "auto", "proxy_url": "http://127.0.0.1:7890"}, {"download_source": "auto"}),
    ],
)
def test_settings_of_earlier_versions_keep_their_meaning(
    tmp_path: Path, saved: dict[str, str], expected: dict[str, str]
) -> None:
    (tmp_path / "data").mkdir()
    (tmp_path / "data/update_settings.json").write_text(
        json.dumps({"show_notes": False, "repo": "someone/fork", **saved})
    )
    app = create_app(Settings(data_dir=tmp_path / "data", fonts_dir=tmp_path / "fonts"))
    with TestClient(app, client=("127.0.0.1", 5000)) as c:
        settings = c.get("/api/v1/updates").json()["settings"]
    defaults = {"download_source": "auto", "download_mirror": "auto", "mirror_url": "", "proxy_url": ""}
    kept = {"show_notes": False, "repo": "someone/fork"}
    assert settings.items() >= {**defaults, **kept, **expected}.items()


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
        {"mirror_url": "http://mirror.example/"},
        {"download_mirror": "https://mirror.example/"},
        {"proxy_url": "127.0.0.1:7890"},
        {"proxy_url": "http://user:secret@127.0.0.1:7890"},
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
