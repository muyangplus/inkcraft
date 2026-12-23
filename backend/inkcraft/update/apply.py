"""Install a downloaded bundle over the current one, and put everything back if that fails."""

from __future__ import annotations

from datetime import datetime, timezone
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import time
from typing import Any
import zipfile

from inkcraft.update.bundle import (
    BUNDLE_PREFIX,
    MANIFEST_NAME,
    UpdateError,
    file_sha256,
    install_lock,
    installed_manifest,
    read_json,
    read_package,
    server_is_running,
    staging_dir,
    write_json,
)

REQUIREMENTS = "windows/requirements-windows.txt"
# cmd.exe reads this file line by line while it runs, so it must not change underneath.
_KEEP_FILES = {"启动墨迹工坊.bat"}
# Files here that the user has edited keep their content.
_KEEP_EDITED_DIRS = ("config/", "fonts/")
# The backup stays in place, so the next start tries again.
_NOT_RESTORED = "还原到更新前的版本时出错：{}。请关闭占用程序文件的软件或重启电脑，再重新启动墨迹工坊。"
_PYPI_INDEXES = ("https://pypi.tuna.tsinghua.edu.cn/simple", "https://pypi.org/simple")


def has_breakpoint(db_path: Path) -> bool:
    """True when the last job stopped partway, so its sheet may still be waiting on the machine."""
    if not db_path.is_file():
        return False
    try:
        conn = sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True)
        try:
            row = conn.execute("SELECT job_id, state FROM jobs ORDER BY rowid DESC LIMIT 1").fetchone()
            if row is None or row[1] == "COMPLETED":
                return False
            return (
                conn.execute("SELECT 1 FROM job_checkpoints WHERE job_id = ? LIMIT 1", (row[0],)).fetchone()
                is not None
            )
        finally:
            conn.close()
    except sqlite3.Error:
        return True  # unknown: leave everything as it is


def run_pending(root: Path) -> str | None:
    """Install what the server has prepared. Returns a message for the console, if any."""
    folder = staging_dir(root)
    if not (folder / "pending.json").is_file() and not (folder / "backup").is_dir():
        return None
    with install_lock(root, lambda: print("另一个窗口正在安装更新，请稍候…", flush=True)):
        return _run_pending(root)


def _run_pending(root: Path) -> str | None:
    folder = staging_dir(root)
    if server_is_running(root):
        return None  # a second window; the first one still uses these files
    try:
        recovered = _restore(root)
    except (OSError, UpdateError) as exc:
        return _NOT_RESTORED.format(exc)
    pending = read_json(folder / "pending.json")
    if pending is None:
        return "上次更新中断，已还原到更新前的版本。" if recovered else None
    mode = pending.get("install")
    if mode != "now":
        if mode != "auto":
            return None
        if has_breakpoint(Path(str(pending.get("db_path", "")))):
            return "有未写完的作业，暂不自动更新。可在「设置」中手动更新。"

    version = str(pending.get("version", ""))
    print(f"正在更新到 {version}，请不要关闭窗口…", flush=True)
    try:
        _install(root, pending)
    except Exception as exc:
        reason = str(exc) if isinstance(exc, UpdateError) else f"{type(exc).__name__}: {exc}"
        try:
            _restore(root)
        except (OSError, UpdateError) as locked:
            return f"更新失败：{reason}\n{_NOT_RESTORED.format(locked)}"
        _finish(folder, version, ok=False, message=reason)
        return f"更新失败，继续使用原版本：{reason}"
    _finish(folder, version, ok=True, message="")
    return f"已更新到 {version}。"


def _finish(folder: Path, version: str, *, ok: bool, message: str) -> None:
    write_json(
        folder / "result.json",
        {
            "version": version,
            "ok": ok,
            "message": message,
            "finished_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        },
    )
    (folder / "pending.json").unlink(missing_ok=True)
    (folder / "pending.zip").unlink(missing_ok=True)


def _install(root: Path, pending: dict[str, Any]) -> None:
    folder = staging_dir(root)
    package = folder / "pending.zip"
    if not package.is_file() or file_sha256(package) != pending.get("sha256"):
        raise UpdateError("更新包已损坏，请重新下载")
    old = installed_manifest(root)
    if old is None:
        raise UpdateError("当前不是便携包安装，不能自动更新")

    with zipfile.ZipFile(package) as zf:
        new = read_package(zf)
        if new["version"] != pending.get("version"):
            raise UpdateError("更新包的版本与发布信息不一致")
        writes, deletes = _plan(root, old["files"], new["files"])
        _install_requirements(root, zf, new["files"])

        backup = folder / "backup"
        shutil.rmtree(backup, ignore_errors=True)
        existing = [rel for rel in [*writes, *deletes, MANIFEST_NAME] if (root / rel).is_file()]
        for rel in existing:
            target = backup / "files" / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(root / rel, target)
        write_json(
            backup / "journal.json",
            {"existing": existing, "added": [rel for rel in writes if rel not in existing]},
        )

        for rel in writes:
            _replace(root / rel, zf.read(BUNDLE_PREFIX + rel))
        for rel in deletes:
            (root / rel).unlink(missing_ok=True)
        _replace(root / MANIFEST_NAME, zf.read(BUNDLE_PREFIX + MANIFEST_NAME))

    _self_check(root)
    (backup / "journal.json").unlink()  # from here on the new version stays
    shutil.rmtree(backup, ignore_errors=True)


def _plan(root: Path, old: dict[str, str], new: dict[str, str]) -> tuple[list[str], list[str]]:
    """Files to write and files to delete."""

    def edited(rel: str) -> bool:
        path = root / rel
        return path.is_file() and file_sha256(path) != old.get(rel)

    writes = []
    for rel, digest in new.items():
        path = root / rel
        if path.is_file():
            if rel in _KEEP_FILES or file_sha256(path) == digest:
                continue
            if rel.startswith(_KEEP_EDITED_DIRS) and edited(rel):
                continue
        elif rel.startswith("fonts/") and rel in old:
            continue  # deleted by the user, or replaced by a font of their own
        writes.append(rel)
    deletes = [
        rel
        for rel in old
        if rel not in new and rel not in _KEEP_FILES and (root / rel).is_file() and not edited(rel)
    ]
    return writes, deletes


def _replace(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".update-tmp")
    tmp.write_bytes(content)
    # Virus scanners open new files for a moment, which blocks a rename on Windows.
    for attempt in range(10):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == 9:
                tmp.unlink(missing_ok=True)
                raise UpdateError(f"文件被占用，无法替换：{path.name}") from None
            time.sleep(0.3)


def _restore(root: Path) -> bool:
    """Undo an installation that did not finish. Safe to repeat."""
    backup = staging_dir(root) / "backup"
    journal = read_json(backup / "journal.json")
    if journal is None:
        return False
    for rel in journal["existing"]:
        saved = backup / "files" / rel
        if not (root / rel).is_file() or file_sha256(root / rel) != file_sha256(saved):
            _replace(root / rel, saved.read_bytes())
    for rel in journal["added"]:
        (root / rel).unlink(missing_ok=True)
    (backup / "journal.json").unlink()
    shutil.rmtree(backup, ignore_errors=True)
    return True


def _find_uv() -> str | None:
    found = shutil.which("uv")
    if found:
        return found
    name = "uv.exe" if os.name == "nt" else "uv"
    for folder in (".local/bin", ".cargo/bin"):
        path = Path.home() / folder / name
        if path.is_file():
            return str(path)
    return None


def _install_requirements(root: Path, zf: zipfile.ZipFile, new_files: dict[str, str]) -> None:
    """Install new dependencies first: the old version keeps working with them if this fails."""
    current = root / REQUIREMENTS
    if REQUIREMENTS not in new_files or (
        current.is_file() and file_sha256(current) == new_files[REQUIREMENTS]
    ):
        return
    uv = _find_uv()
    if uv is None:
        raise UpdateError("新版本需要安装新的依赖，但找不到 uv；请下载新版本后运行「安装Windows环境.bat」")
    wanted = staging_dir(root) / "requirements.txt"
    wanted.write_bytes(zf.read(BUNDLE_PREFIX + REQUIREMENTS))
    try:
        for index in _PYPI_INDEXES:
            print("正在安装新版本需要的依赖…", flush=True)
            done = subprocess.run(
                [uv, "pip", "install", "--python", sys.executable, "-r", str(wanted), "--index-url", index],
                cwd=root,
                check=False,
            )
            if done.returncode == 0:
                return
    finally:
        wanted.unlink(missing_ok=True)
    raise UpdateError("新版本需要的依赖安装失败，请检查网络")


def _self_check(root: Path) -> None:
    """Make sure the new version can load before the old one is given up."""
    try:
        done = subprocess.run(
            [sys.executable, "-c", "import inkcraft.api.app"],
            cwd=root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=300,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise UpdateError("新版本无法启动") from exc
    if done.returncode != 0:
        lines = done.stderr.strip().splitlines()
        raise UpdateError(f"新版本无法启动（{lines[-1] if lines else done.returncode}）")
