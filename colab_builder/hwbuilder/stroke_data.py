"""Standard stroke-order data (MakeMeAHanzi `graphics.txt`) kept on this machine.

Builds without it only know the built-in characters, so hanzi the writer never wrote are left out of
the font. The file is about 30 MB and has its own licence (Arphic Public License), so it is fetched
on request and never shipped with the repository.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
import shutil
from typing import Callable
import urllib.error
import urllib.request

STROKE_DATA_URL = (
    "https://raw.githubusercontent.com/skishore/makemeahanzi/"
    "bddc96d41bef78427ed0e034e9f7e31d71fd1b92/graphics.txt"
)
STROKE_DATA_SHA256 = "a28c478b5178e98f67f510b2d52fde08a69dc664654ef43498253b9b764d46ee"
STROKE_DATA_BYTES = 30_778_076
_CHUNK = 256 * 1024

DownloadProgress = Callable[[int, int], None]


def stroke_data_path(data_dir: str | Path | None = None) -> Path:
    """Where the stroke data lives: `<data_dir>/font_builder/priors/graphics.txt`."""
    if data_dir is None:
        env = os.environ.get("INKCRAFT_DATA_DIR")
        data_dir = Path(env).expanduser() if env else Path(__file__).resolve().parents[2] / "data"
    return Path(data_dir) / "font_builder" / "priors" / "graphics.txt"


def is_stroke_data_ready(path: str | Path) -> bool:
    p = Path(path)
    return p.is_file() and p.stat().st_size == STROKE_DATA_BYTES


def _install(part: Path, dest: Path) -> Path:
    digest = hashlib.sha256()
    with part.open("rb") as fh:
        while chunk := fh.read(_CHUNK):
            digest.update(chunk)
    if digest.hexdigest() != STROKE_DATA_SHA256:
        part.unlink(missing_ok=True)
        raise RuntimeError("标准笔顺数据校验失败：文件不完整，或不是所需版本，请重试。")
    part.replace(dest)
    return dest


def install_stroke_data(source: str | Path, dest: str | Path) -> Path:
    """Copy a manually downloaded `graphics.txt` into place after checking its contents."""
    src, out = Path(source), Path(dest)
    if not src.is_file():
        raise FileNotFoundError(f"未找到文件：{src}")
    out.parent.mkdir(parents=True, exist_ok=True)
    part = out.with_suffix(".part")
    shutil.copyfile(src, part)
    return _install(part, out)


def download_stroke_data(dest: str | Path, progress: DownloadProgress | None = None) -> Path:
    """Download the pinned stroke data, verify its SHA-256, and move it into place."""
    out = Path(dest)
    out.parent.mkdir(parents=True, exist_ok=True)
    part = out.with_suffix(".part")
    url = os.environ.get("INKCRAFT_STROKE_DATA_URL") or STROKE_DATA_URL
    try:
        with urllib.request.urlopen(url, timeout=30) as resp, part.open("wb") as fh:  # noqa: S310
            done = 0
            while chunk := resp.read(_CHUNK):
                fh.write(chunk)
                done += len(chunk)
                if done > STROKE_DATA_BYTES:
                    break
                if progress is not None:
                    progress(done, STROKE_DATA_BYTES)
    except (urllib.error.URLError, OSError, ValueError) as exc:
        part.unlink(missing_ok=True)
        raise RuntimeError(
            f"下载标准笔顺数据失败（{exc}）。可在能联网的电脑上下载 graphics.txt，"
            f"再用 python -m hwbuilder stroke-data --from-file 导入，或直接放到 {out}。"
        ) from exc
    return _install(part, out)
