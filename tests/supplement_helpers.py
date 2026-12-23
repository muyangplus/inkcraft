"""Small fonts and synthetic scans for the supplement tests."""

from __future__ import annotations

from pathlib import Path
import sqlite3
from typing import Any

import numpy as np

from hwbuilder.local_runner import build_synthetic_scans
from hwbuilder.priors import load_builtin_priors
from hwbuilder.sheet_gen import SheetConfig, SheetManifest, generate_collection_sheets
from hwbuilder.skel_resample import resample_stroke
from hwfont_sdk import HwFontMeta, HwFontWriter

LINE = [np.array([[100, 200], [500, 300], [800, 600]])]


def make_font(path: Path, chars: str = "永和九年", **meta: Any) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    writer = HwFontWriter(path, HwFontMeta(**{"writer_name": "张三", "writer_id": "w1", "version": "1.2.0", **meta}))
    for ch in chars:
        for i in range(3):
            writer.add_variant(ch, [LINE[0] + i * 20], source="scan", weight=1.5, scan_png=b"png", thumb_png=b"t")
    writer.set_kerning(chars[0], chars[1], -30)
    return writer.finalize()


def dump(path: Path) -> dict[str, list[tuple]]:
    conn = sqlite3.connect(path)
    try:
        tables = ("glyphs", "variants", "kerning", "variant_assets")
        return {t: conn.execute(f"SELECT * FROM {t} ORDER BY 1, 2").fetchall() for t in tables}
    finally:
        conn.close()


def make_sheet(tmp: Path, chars: str, repeats: int = 1, rows: int = 8) -> tuple[SheetManifest, Path]:
    cfg = SheetConfig(rows=rows, cols=8, repeat_ascii=repeats, repeat_cjk=repeats)
    manifest = generate_collection_sheets(chars, out_dir=tmp / "sheet", config=cfg, render_previews=False)
    return manifest, tmp / "sheet" / manifest.pdf_path


def scan(manifest: SheetManifest, pdf: Path, out: Path, *, leave_blank: str = "") -> list[Path]:
    filled = SheetManifest(**{**manifest.__dict__, "pages": []})
    for page in manifest.pages:
        cells = [c for c in page.cells if c.char not in leave_blank]
        filled.pages.append(type(page)(page.page_index, page.preview_png, cells))
    return build_synthetic_scans(filled, pdf, out, max_pages=99)


HANZI = "一二三四五六七八九十人大小中上下口日月山水火木土工力文永和年学习书写字笔机系统数实验测试公式图表的与分析报告控制手页行正果结"


def lean(strokes: list[np.ndarray], jitter: np.random.Generator | None = None) -> list[np.ndarray]:
    """A made-up handwriting: leans to the right, squat, and horizontal strokes rise."""
    out = []
    for s in strokes:
        p = resample_stroke(np.asarray(s, dtype=float), max_dist=60.0)
        x, y = p[:, 0], p[:, 1]
        q = np.column_stack([x * 0.9 + 60 - 0.18 * (y - 500), 500 + (y - 500) * 0.75 - 0.12 * (x - 500)])
        out.append(np.clip(q + (jitter.normal(0, 4, 2) if jitter is not None else 0), 0, 1000))
    return out


def make_written_font(path: Path, chars: str, *, source: str = "scan", variants: int = 2, **meta: Any) -> Path:
    """A font whose hanzi are the standard strokes in the `lean` handwriting."""
    path.parent.mkdir(parents=True, exist_ok=True)
    rng, templates = np.random.default_rng(5), load_builtin_priors()
    writer = HwFontWriter(path, HwFontMeta(**{"writer_name": "张三", "writer_id": "w1", **meta}))
    for ch in chars:
        for i in range(variants):
            # Like a real build: further variants of a handwritten character are "generated"
            writer.add_variant(ch, lean(templates[ch], rng), source=source if i == 0 else "generated")
    if len(chars) > 1:
        writer.set_kerning(chars[0], chars[1], -30)
    return writer.finalize()
