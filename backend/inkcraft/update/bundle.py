"""Release bundle manifest, version order, and the files shared by server and installer."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import time
from typing import IO, Any
import zipfile

MANIFEST_NAME = "bundle.json"
BUNDLE_PREFIX = "inkcraft-windows/"
ASSET_NAME = "inkcraft-windows-portable.zip"
# Exit code that asks the launcher to install the update and start the server again.
RESTART_EXIT_CODE = 75
# Set by the launcher; without it nobody would act on the exit code.
LAUNCHER_ENV = "INKCRAFT_LAUNCHER"

MAX_UNPACKED_BYTES = 1024**3
# Never touched by an update, whatever a bundle contains.
_PROTECTED_TOP = {"data", "runtime", "source", "dist", ".git", ".venv", ".venv-cuda", ".venv-mineru"}
_PROTECTED_FILES = {".env", "config/mineru.env"}

_VERSION_RE = re.compile(r"v?(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?")


class UpdateError(Exception):
    """An update problem, worded for the user."""


def version_key(text: str) -> tuple[Any, ...] | None:
    """Sort key in semantic version order, or None when ``text`` is not a version."""
    match = _VERSION_RE.fullmatch(text.strip())
    if match is None:
        return None
    major, minor, patch, pre = match.groups()
    parts = tuple((0, int(p), "") if p.isdigit() else (1, 0, p) for p in pre.split(".")) if pre else ()
    return int(major), int(minor), int(patch), pre is None, parts


def is_newer(candidate: str, current: str) -> bool:
    a, b = version_key(candidate), version_key(current)
    return a is not None and b is not None and a > b


def file_sha256(path: Path) -> str:
    with path.open("rb") as fh:
        return hashlib.file_digest(fh, "sha256").hexdigest()


def is_updatable_path(rel: str) -> bool:
    """True for a plain relative path outside user data."""
    if not rel or "\\" in rel or ":" in rel or "\0" in rel:
        return False
    path = PurePosixPath(rel)
    if path.is_absolute() or ".." in path.parts or path.as_posix() != rel:
        return False
    # Windows ignores case, and trailing dots and spaces.
    folded = [part.rstrip(". ").lower() for part in path.parts]
    return all(folded) and folded[0] not in _PROTECTED_TOP and "/".join(folded) not in _PROTECTED_FILES


def _parse_manifest(raw: bytes) -> dict[str, Any]:
    try:
        data = json.loads(raw)
        version, files = data["version"], data["files"]
    except (ValueError, KeyError, TypeError) as exc:
        raise UpdateError("更新包的文件清单无法读取") from exc
    if version_key(str(version)) is None or not isinstance(files, dict) or not files:
        raise UpdateError("更新包的文件清单无法读取")
    return {"version": str(version), "files": files}


def installed_manifest(root: Path) -> dict[str, Any] | None:
    """Manifest of a release bundle, or None for a source checkout."""
    path = root / MANIFEST_NAME
    if not path.is_file() or (root / ".git").exists():
        return None
    try:
        return _parse_manifest(path.read_bytes())
    except (OSError, UpdateError):
        return None


def read_package(zf: zipfile.ZipFile) -> dict[str, Any]:
    """Validate a downloaded bundle completely and return its manifest."""
    try:
        manifest = _parse_manifest(zf.read(BUNDLE_PREFIX + MANIFEST_NAME))
    except KeyError as exc:
        raise UpdateError("更新包缺少文件清单") from exc
    infos = {info.filename: info for info in zf.infolist()}
    total = 0
    for rel, digest in manifest["files"].items():
        if not is_updatable_path(rel):
            raise UpdateError(f"更新包含有不允许的路径：{rel}")
        info = infos.get(BUNDLE_PREFIX + rel)
        if info is None:
            raise UpdateError(f"更新包缺少文件：{rel}")
        total += info.file_size
        if total > MAX_UNPACKED_BYTES:
            raise UpdateError("更新包过大")
        with zf.open(info) as fh:
            if hashlib.file_digest(fh, "sha256").hexdigest() != digest:
                raise UpdateError(f"更新包中的文件已损坏：{rel}")
    return manifest


def staging_dir(root: Path) -> Path:
    return root / "data" / "updates"


def write_json(path: Path, data: dict[str, Any]) -> None:
    """Replace a small state file; a crash leaves the old or the new one."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with tmp.open("w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


def read_json(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


# ---------------------------------------------------------------------------
# Which servers are running from this folder
# ---------------------------------------------------------------------------

def _try_lock(fh: IO[bytes]) -> bool:
    try:
        if os.name == "nt":
            import msvcrt

            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)  # type: ignore[attr-defined]
        else:
            import fcntl

            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True


@contextmanager
def running_marker(root: Path) -> Iterator[None]:
    """Mark a server as running; the system releases the lock even after a crash."""
    folder = staging_dir(root)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"run-{os.getpid()}.lock"
    with path.open("wb") as fh:
        _try_lock(fh)
        yield
    path.unlink(missing_ok=True)


@contextmanager
def install_lock(root: Path, on_wait: Callable[[], None]) -> Iterator[None]:
    """Let one launcher at a time replace files; the others wait here until it is done."""
    folder = staging_dir(root)
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / "install.lock").open("wb") as fh:
        if not _try_lock(fh):
            on_wait()
            while not _try_lock(fh):
                time.sleep(0.3)
        yield


def server_is_running(root: Path) -> bool:
    for path in staging_dir(root).glob("run-*.lock"):
        try:
            with path.open("r+b") as fh:
                if not _try_lock(fh):
                    return True
            path.unlink(missing_ok=True)
        except OSError:
            return True
    return False
