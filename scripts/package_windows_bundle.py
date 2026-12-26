#!/usr/bin/env python3
"""Package a clean, portable Windows release bundle (`dist/inkcraft-windows-portable.zip`)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from inkcraft import __version__  # noqa: E402
from inkcraft.update.bundle import BUNDLE_PREFIX, MANIFEST_NAME, is_updatable_path  # noqa: E402

OUT_ZIP = ROOT / "dist" / "inkcraft-windows-portable.zip"

EXCLUDE_TOP_LEVEL_DIRS = {
    "data",
    "dist",
    "source",
    "cuda_font_kit",
    "runtime",
}
EXCLUDE_ANYWHERE_DIRS = {
    ".venv",
    ".venv-cuda",
    ".venv-mineru",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    ".git",
    ".mypy_cache",
    ".ruff_cache",
}
# Local settings and credentials
EXCLUDE_FILES = {"config/mineru.env", MANIFEST_NAME}
# Screenshots for readers on GitHub, larger than the rest of the bundle together
DOC_IMAGES = "docs/images"
# Any other font is modelled on somebody's personal handwriting (see .gitignore)
BUNDLED_FONTS = {"lin_kaishu.hwfont", "chen_xingshu.hwfont", "su_engineering.hwfont"}
EXCLUDE_SUFFIXES = {".pyc", ".pyo", ".db", ".db-wal", ".db-shm", ".log"}


def should_include(path: Path) -> bool:
    rel = path.relative_to(ROOT)
    if rel.parts and rel.parts[0] in EXCLUDE_TOP_LEVEL_DIRS:
        return False
    for part in rel.parts:
        if part in EXCLUDE_ANYWHERE_DIRS:
            return False
    if path.suffix.lower() in EXCLUDE_SUFFIXES:
        return False
    if rel.as_posix() in EXCLUDE_FILES or rel.is_relative_to(DOC_IMAGES):
        return False
    if path.name.startswith(".env") and path.name != ".env.example":
        return False
    if path.suffix.lower() == ".hwfont" and path.name not in BUNDLED_FONTS:
        return False
    return True


def build_bundle() -> Path:
    dist_index = ROOT / "frontend" / "dist" / "index.html"
    if not dist_index.is_file():
        raise FileNotFoundError("frontend/dist/index.html missing; run `npm --prefix frontend run build` first.")

    OUT_ZIP.parent.mkdir(parents=True, exist_ok=True)
    if OUT_ZIP.exists():
        OUT_ZIP.unlink()

    files: dict[str, str] = {}
    with zipfile.ZipFile(OUT_ZIP, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for file_path in sorted(ROOT.rglob("*")):
            if not file_path.is_file():
                continue
            if not should_include(file_path):
                continue
            rel = file_path.relative_to(ROOT).as_posix()
            if not is_updatable_path(rel):
                raise RuntimeError(f"Installed copies would refuse an update containing {rel}")
            zf.write(file_path, BUNDLE_PREFIX + rel)
            files[rel] = hashlib.sha256(file_path.read_bytes()).hexdigest()
        # Lets an installed copy verify an update and tell edited files from original ones
        manifest = {"version": __version__, "files": files}
        zf.writestr(BUNDLE_PREFIX + MANIFEST_NAME, json.dumps(manifest, ensure_ascii=False, indent=1))

    if "frontend/dist/index.html" not in files:
        raise RuntimeError("Packaged Windows bundle is missing frontend/dist/index.html")

    size_mb = OUT_ZIP.stat().st_size / (1024 * 1024)
    print(f"[OK] Packaged {len(files)} files -> {OUT_ZIP} ({size_mb:.2f} MB)")
    return OUT_ZIP


if __name__ == "__main__":
    build_bundle()
