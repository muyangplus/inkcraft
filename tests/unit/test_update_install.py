"""Release bundles: manifest checks, installing over an older copy, and undoing a failed update."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import threading
import zipfile

import pytest

from inkcraft.update import apply
from inkcraft.update.bundle import (
    BUNDLE_PREFIX,
    MANIFEST_NAME,
    UpdateError,
    file_sha256,
    is_newer,
    is_updatable_path,
    read_json,
    read_package,
    running_marker,
    server_is_running,
    staging_dir,
    write_json,
)

OLD = {
    "app.py": "old",
    "gone.py": "removed later",
    "edited-gone.py": "removed later",
    "config/default_profiles.json": "[]",
    "config/other.json": "1",
    "启动墨迹工坊.bat": "old launcher",
}
NEW = {
    "app.py": "new",
    "pkg/added.py": "added",
    "config/default_profiles.json": "[1]",
    "config/other.json": "2",
    "启动墨迹工坊.bat": "new launcher",
}


def _manifest(version: str, files: dict[str, str]) -> bytes:
    hashes = {rel: hashlib.sha256(text.encode()).hexdigest() for rel, text in files.items()}
    return json.dumps({"version": version, "files": hashes}).encode()


def make_package(path: Path, version: str, files: dict[str, str], manifest: bytes | None = None) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as zf:
        for rel, text in files.items():
            zf.writestr(BUNDLE_PREFIX + rel, text)
        zf.writestr(BUNDLE_PREFIX + MANIFEST_NAME, manifest or _manifest(version, files))
    return file_sha256(path)


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """An installed 1.0.0 with an update to 1.1.0 waiting."""
    root = tmp_path / "app"
    for rel, text in OLD.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text, encoding="utf-8")
    (root / MANIFEST_NAME).write_bytes(_manifest("1.0.0", OLD))
    _stage(root)
    monkeypatch.setattr(apply, "_self_check", lambda _root: None)
    return root


def _stage(root: Path, install: str = "auto", **changes: str) -> None:
    sha = make_package(staging_dir(root) / "pending.zip", "1.1.0", NEW)
    pending = {"version": "1.1.0", "sha256": sha, "install": install, "db_path": str(root / "data/app.db")}
    write_json(staging_dir(root) / "pending.json", {**pending, **changes})


def _tree(root: Path) -> dict[str, str]:
    return {
        p.relative_to(root).as_posix(): p.read_text(encoding="utf-8")
        for p in root.rglob("*")
        if p.is_file() and "data" not in p.relative_to(root).parts
    }


def _interrupted_job(root: Path, state: str) -> None:
    conn = sqlite3.connect(root / "data" / "app.db")
    conn.execute("CREATE TABLE jobs (job_id TEXT, state TEXT)")
    conn.execute("CREATE TABLE job_checkpoints (job_id TEXT)")
    conn.execute("INSERT INTO jobs VALUES ('j', ?)", (state,))
    conn.execute("INSERT INTO job_checkpoints VALUES ('j')")
    conn.commit()
    conn.close()


@pytest.mark.parametrize(
    ("candidate", "current", "newer"),
    [
        ("2.2.0", "2.1.0", True),
        ("v2.10.0", "2.9.9", True),
        ("2.1.0", "2.1.0", False),
        ("2.2.0-rc.1", "2.1.0", True),
        ("2.2.0", "2.2.0-rc.1", True),
        ("2.2.0-rc.10", "2.2.0-rc.9", True),
        ("2.2.0-rc.1", "2.2.0", False),
        ("latest", "2.1.0", False),
    ],
)
def test_version_order(candidate: str, current: str, newer: bool) -> None:
    assert is_newer(candidate, current) is newer


@pytest.mark.parametrize(
    "rel",
    ["../x", "/etc/x", "C:/x", "a\\b", "a/../b", "a//b", "data/app.db", "DATA/app.db", "data./x", ".venv/x", ".env",
     "config/mineru.env", ""],
)
def test_unsafe_and_user_paths_are_refused(rel: str) -> None:
    assert not is_updatable_path(rel)


@pytest.mark.parametrize(
    ("files", "manifest", "reason"),
    [
        ({"a": "x"}, _manifest("1.1.0", {"a": "y"}), "损坏"),
        ({"a": "x"}, _manifest("1.1.0", {"a": "x", "b": "x"}), "缺少文件"),
        ({"../a": "x"}, None, "不允许的路径"),
        ({"a": "x"}, b"[]", "清单"),
    ],
)
def test_bad_packages_are_refused(
    tmp_path: Path, files: dict[str, str], manifest: bytes | None, reason: str
) -> None:
    make_package(tmp_path / "p.zip", "1.1.0", files, manifest)
    with zipfile.ZipFile(tmp_path / "p.zip") as zf, pytest.raises(UpdateError, match=reason):
        read_package(zf)


def test_update_keeps_user_files(root: Path) -> None:
    (root / "config/default_profiles.json").write_text("[mine]")
    (root / "edited-gone.py").write_text("mine")
    (root / "fonts").mkdir()
    (root / "fonts/me.hwfont").write_text("mine")

    assert apply.run_pending(root) == "已更新到 1.1.0。"

    tree = _tree(root)
    assert json.loads(tree.pop(MANIFEST_NAME))["version"] == "1.1.0"
    assert tree == {
        "app.py": "new",
        "pkg/added.py": "added",
        "config/default_profiles.json": "[mine]",
        "config/other.json": "2",
        "edited-gone.py": "mine",
        "fonts/me.hwfont": "mine",
        "启动墨迹工坊.bat": "old launcher",
    }
    result = read_json(staging_dir(root) / "result.json")
    assert result is not None and result["ok"] is True
    assert {p.name for p in staging_dir(root).iterdir()} == {"result.json", "install.lock"}
    assert apply.run_pending(root) is None


def test_version_that_does_not_start_is_undone(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    before = _tree(root)

    def broken(_root: Path) -> None:
        assert (root / "app.py").read_text() == "new"
        raise UpdateError("新版本无法启动")

    monkeypatch.setattr(apply, "_self_check", broken)
    assert "继续使用原版本" in (apply.run_pending(root) or "")
    assert _tree(root) == before
    result = read_json(staging_dir(root) / "result.json")
    assert result is not None and result["ok"] is False and result["version"] == "1.1.0"


def test_power_loss_while_replacing_files_is_undone(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    before = _tree(root)
    replace = apply._replace

    def cut(path: Path, content: bytes) -> None:
        if path.name == "added.py":
            raise KeyboardInterrupt
        replace(path, content)

    monkeypatch.setattr(apply, "_replace", cut)
    with pytest.raises(KeyboardInterrupt):
        apply.run_pending(root)
    assert _tree(root) != before
    monkeypatch.setattr(apply, "_replace", replace)
    (staging_dir(root) / "pending.json").unlink()
    assert "已还原" in (apply.run_pending(root) or "")
    assert _tree(root) == before


def test_damaged_download_is_not_installed(root: Path) -> None:
    before = _tree(root)
    with (staging_dir(root) / "pending.zip").open("ab") as fh:
        fh.write(b"x")
    assert "已损坏" in (apply.run_pending(root) or "")
    assert _tree(root) == before


def test_unfinished_job_holds_back_automatic_updates_only(root: Path) -> None:
    _interrupted_job(root, "ABORTED")
    assert "未写完" in (apply.run_pending(root) or "")
    assert (root / "app.py").read_text() == "old"
    _stage(root, "now")
    assert apply.run_pending(root) == "已更新到 1.1.0。"


def test_finished_job_does_not_hold_back_updates(root: Path) -> None:
    _interrupted_job(root, "COMPLETED")
    assert apply.run_pending(root) == "已更新到 1.1.0。"


def test_nothing_happens_when_automatic_updates_are_off(root: Path) -> None:
    _stage(root, "hold")
    assert apply.run_pending(root) is None
    assert (root / "app.py").read_text() == "old"


def test_another_running_server_blocks_the_update(root: Path) -> None:
    code = (
        "import sys; from pathlib import Path; from inkcraft.update.bundle import running_marker\n"
        "with running_marker(Path(sys.argv[1])):\n    print('up', flush=True); sys.stdin.read()"
    )
    backend = Path(apply.__file__).parents[2]
    with subprocess.Popen(
        [sys.executable, "-c", code, str(root)], cwd=backend, stdin=subprocess.PIPE, stdout=subprocess.PIPE
    ) as server:
        assert server.stdout is not None and server.stdout.readline().strip() == b"up"
        assert apply.run_pending(root) is None
        assert (root / "app.py").read_text() == "old"
        server.kill()  # a crash leaves the marker file behind, but not the lock
    assert not server_is_running(root)
    assert apply.run_pending(root) == "已更新到 1.1.0。"


def test_marker_disappears_with_the_server(root: Path) -> None:
    with running_marker(root):
        assert server_is_running(root)
    assert not list(staging_dir(root).glob("run-*"))


def test_new_dependencies_are_installed_first(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    files = {**NEW, apply.REQUIREMENTS: "numpy\n"}
    sha = make_package(staging_dir(root) / "pending.zip", "1.1.0", files)
    calls: list[list[str]] = []

    def run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        calls.append(cmd)
        assert (root / "app.py").read_text() == "old"
        return subprocess.CompletedProcess(cmd, 1)

    monkeypatch.setattr(apply, "_find_uv", lambda: "uv")
    monkeypatch.setattr(apply.subprocess, "run", run)
    write_json(staging_dir(root) / "pending.json", {"version": "1.1.0", "sha256": sha, "install": "now"})
    assert "依赖安装失败" in (apply.run_pending(root) or "")
    assert len(calls) == 2  # mirror, then the official index
    assert (root / "app.py").read_text() == "old"


def test_deleted_or_replaced_fonts_do_not_come_back(root: Path) -> None:
    """The newest file of a writer wins, so a restored sample would hide the user's own font."""
    old = {**OLD, "fonts/sample.hwfont": "sample", "config/unused.json": "1"}
    (root / MANIFEST_NAME).write_bytes(_manifest("1.0.0", old))
    new = {**NEW, "fonts/sample.hwfont": "sample 2", "fonts/another.hwfont": "new", "config/unused.json": "2"}
    sha = make_package(staging_dir(root) / "pending.zip", "1.1.0", new)
    write_json(staging_dir(root) / "pending.json", {"version": "1.1.0", "sha256": sha, "install": "now"})
    assert apply.run_pending(root) == "已更新到 1.1.0。"
    tree = _tree(root)
    assert "fonts/sample.hwfont" not in tree
    assert tree["fonts/another.hwfont"] == "new"
    assert tree["config/unused.json"] == "2"


def test_second_window_waits_for_the_installation(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Double-clicking the launcher twice must not install, or undo, the same update twice."""
    installing, go_on = threading.Event(), threading.Event()
    checks: list[str] = []

    def check(_root: Path) -> None:
        checks.append((root / "app.py").read_text())
        installing.set()
        assert go_on.wait(10)

    monkeypatch.setattr(apply, "_self_check", check)
    first: list[str | None] = []
    installer = threading.Thread(target=lambda: first.append(apply.run_pending(root)))
    installer.start()
    assert installing.wait(10)
    code = "import sys; from pathlib import Path; from inkcraft.update.apply import run_pending\nprint(run_pending(Path(sys.argv[1])))"
    with subprocess.Popen(
        [sys.executable, "-c", code, str(root)],
        cwd=Path(apply.__file__).parents[2],
        stdout=subprocess.PIPE,
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
    ) as second:
        with pytest.raises(subprocess.TimeoutExpired):
            second.wait(3)
        assert (root / "app.py").read_text() == "new"
        go_on.set()
        installer.join(10)
        assert second.stdout is not None
        said = second.stdout.read().decode()
        assert second.wait(20) == 0
    assert "正在更新到" not in said and said.strip().endswith("None")
    assert first == ["已更新到 1.1.0。"]
    assert checks == ["new"]
    assert (root / "app.py").read_text() == "new"


def test_files_that_cannot_be_put_back_are_reported(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    before = _tree(root)
    replace = apply._replace

    def locked(path: Path, content: bytes) -> None:
        if path.name == "app.py" and content == b"old":
            raise UpdateError("文件被占用，无法替换：app.py")
        replace(path, content)

    def broken(_root: Path) -> None:
        raise UpdateError("新版本无法启动")

    monkeypatch.setattr(apply, "_self_check", broken)
    monkeypatch.setattr(apply, "_replace", locked)
    assert "还原" in (apply.run_pending(root) or "")
    assert "还原" in (apply.run_pending(root) or "")  # still locked
    monkeypatch.setattr(apply, "_replace", replace)
    assert "继续使用原版本" in (apply.run_pending(root) or "")
    assert _tree(root) == before
