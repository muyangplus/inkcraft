"""Copybooks: practice sheets with a writer's own glyphs as models in a character grid.

`plan_copybook` decides what goes into which cell. The PDF and the pages for the writing machine are both
drawn from that plan, so a printed grid and models written onto it afterwards line up.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from functools import cached_property
from typing import Literal
import unicodedata

import numpy as np
import pymupdf
from pydantic import Field

from hwfont_sdk import HwFontReader
from inkcraft.api.schemas import ComposedPage, ContractModel, MissingGlyphBox, StrokeItem

# Stands in for the document of a layout made from a copybook
COPYBOOK_DOC_ID = "__copybook__"

PAGE_W_MM, PAGE_H_MM = 210.0, 297.0
MARGIN_MM = 15.0
MM_TO_PT = 72.0 / 25.4
MAX_TEXT = 10_000
MAX_PAGES = 100
# Glyphs live in a 1000-unit square; this much of the cell is used for it
_GLYPH_FILL = 0.88
_PEN_WIDTH = 0.045  # of the cell size
_GRID_RGB = {
    "red": (0.80, 0.22, 0.20),
    "green": (0.20, 0.55, 0.36),
    "blue": (0.24, 0.45, 0.75),
    "gray": (0.50, 0.50, 0.50),
}

Role = Literal["model", "trace"]


class CopybookConfig(ContractModel):
    text: str = Field(max_length=MAX_TEXT)
    mode: Literal["practice", "copy"] = Field(
        default="practice", description="practice：每字一行，范字、描红、空格；copy：按原文逐格排"
    )
    grid: Literal["tian", "mi", "square"] = Field(default="tian", description="田字格、米字格、方格")
    cell_mm: float = Field(default=15.0, ge=8.0, le=40.0)
    grid_color: Literal["red", "green", "blue", "gray"] = "green"
    shade: float = Field(default=0.35, ge=0.1, le=1.0, description="描红与通篇临摹范字的深浅，1 为黑")
    traces: int = Field(default=3, ge=0, le=20, description="practice：每行描红几格")
    blank_rows: bool = Field(default=False, description="copy：每行范字下面留一行空格")
    print_models: bool = Field(default=True, description="为 false 时只印格子，范字留给写字机写")


@dataclass(frozen=True)
class Cell:
    page: int
    row: int
    col: int
    char: str
    role: Role


@dataclass
class CopybookPlan:
    config: CopybookConfig
    cols: int
    rows: int
    page_count: int
    cells: list[Cell]

    @cached_property
    def origin_mm(self) -> tuple[float, float]:
        size = self.config.cell_mm
        return (PAGE_W_MM - self.cols * size) / 2, (PAGE_H_MM - self.rows * size) / 2

    def missing(self, reader: HwFontReader) -> list[tuple[str, int]]:
        """Characters the font lacks, most frequent first. Their cells stay empty."""
        counts = Counter(c.char for c in self.cells if c.role == "model" or self.config.mode == "copy")
        return [(ch, n) for ch, n in counts.most_common() if not reader.has(ch)]


def _is_practised(ch: str) -> bool:
    """Characters worth a row of their own: no blanks, no punctuation."""
    return unicodedata.category(ch)[0] in "LNS"


def plan_copybook(config: CopybookConfig) -> CopybookPlan:
    """Lay the text out on A4. Raises ValueError when there is nothing to write or too much of it."""
    cols = int((PAGE_W_MM - 2 * MARGIN_MM) // config.cell_mm)
    rows = int((PAGE_H_MM - 2 * MARGIN_MM) // config.cell_mm)
    lines: list[list[tuple[int, str, Role]]] = []  # (column, character, role) of every used row
    if config.mode == "practice":
        for ch in dict.fromkeys(c for c in config.text if _is_practised(c)):
            traces = min(config.traces, cols - 1)
            lines.append([(0, ch, "model"), *((1 + i, ch, "trace") for i in range(traces))])
    else:
        for paragraph in config.text.splitlines():
            chars = paragraph.rstrip()
            for start in range(0, len(chars), cols):
                part = chars[start : start + cols]
                lines.append(
                    [(i, ch, "trace") for i, ch in enumerate(part) if not ch.isspace() and ch.isprintable()]
                )
    if not any(lines):
        raise ValueError("没有可以写进格子的字")
    step = 2 if config.mode == "copy" and config.blank_rows else 1
    per_page = rows // step
    page_count = -(-len(lines) // per_page)
    if page_count > MAX_PAGES:
        raise ValueError(f"共 {page_count} 页，超过 {MAX_PAGES} 页的上限，请减少文字或缩小格子")
    cells = [
        Cell(i // per_page, i % per_page * step, col, ch, role)
        for i, line in enumerate(lines)
        for col, ch, role in line
    ]
    return CopybookPlan(config, cols, rows, page_count, cells)


def copybook_cache_prefix(reader: HwFontReader) -> str:
    """Start of the cache key of layouts made from this version of the font. They are never reused."""
    return f"copybook:{reader.meta.content_sha256}:"


class _Glyphs:
    """Strokes of the best variant of each character, relative to the cell and in units of its size."""

    def __init__(self, reader: HwFontReader) -> None:
        self._reader = reader
        self._cache: dict[str, list[np.ndarray]] = {}

    def get(self, ch: str) -> list[np.ndarray]:
        if ch not in self._cache:
            self._cache[ch] = self._load(ch)
        return self._cache[ch]

    def _load(self, ch: str) -> list[np.ndarray]:
        variants = self._reader.variants(ch)
        if not variants:
            return []
        best = max(variants, key=lambda v: v.quality)
        strokes = [np.asarray(s.pts, dtype=np.float64)[:, :2] for s in best.strokes]
        x0, y0, x1, y1 = best.bbox
        # Punctuation keeps its place at the lower left; everything else is centred, hanzi in both
        # directions, letters and digits only sideways so that they keep a common baseline
        dx = dy = 0.0
        if unicodedata.category(ch)[0] != "P":
            dx = 500.0 - (x0 + x1) / 2
            if unicodedata.east_asian_width(ch) == "W":
                dy = 500.0 - (y0 + y1) / 2
        return [(s + (dx - 500.0, dy - 500.0)) / 1000.0 * _GLYPH_FILL + 0.5 for s in strokes]


def _cell_strokes(plan: CopybookPlan, glyphs: _Glyphs, cell: Cell) -> list[np.ndarray]:
    ox, oy = plan.origin_mm
    corner = np.array([ox + cell.col * plan.config.cell_mm, oy + cell.row * plan.config.cell_mm])
    return [corner + s * plan.config.cell_mm for s in glyphs.get(cell.char)]


def _grid_lines(plan: CopybookPlan) -> list[tuple[float, float, float, float]]:
    """Cell borders as full-length lines."""
    (ox, oy), size = plan.origin_mm, plan.config.cell_mm
    right, bottom = ox + plan.cols * size, oy + plan.rows * size
    return [(ox, oy + r * size, right, oy + r * size) for r in range(plan.rows + 1)] + [
        (ox + c * size, oy, ox + c * size, bottom) for c in range(plan.cols + 1)
    ]


def _guide_lines(plan: CopybookPlan) -> list[tuple[float, float, float, float]]:
    """Dashed helper lines inside the cells."""
    if plan.config.grid == "square":
        return []
    (ox, oy), size = plan.origin_mm, plan.config.cell_mm
    lines = []
    for r in range(plan.rows):
        for c in range(plan.cols):
            x0, y0 = ox + c * size, oy + r * size
            x1, y1, xm, ym = x0 + size, y0 + size, x0 + size / 2, y0 + size / 2
            lines += [(x0, ym, x1, ym), (xm, y0, xm, y1)]
            if plan.config.grid == "mi":
                lines += [(x0, y0, x1, y1), (x1, y0, x0, y1)]
    return lines


def render_pdf(plan: CopybookPlan, reader: HwFontReader, *, only_page: int | None = None) -> pymupdf.Document:
    """Vector PDF of the copybook, or of one page of it. The caller closes the document."""
    config, glyphs = plan.config, _Glyphs(reader)
    doc = pymupdf.open()
    for page_index in range(plan.page_count) if only_page is None else [only_page]:
        page = doc.new_page(width=PAGE_W_MM * MM_TO_PT, height=PAGE_H_MM * MM_TO_PT)
        color = _GRID_RGB[config.grid_color]
        for lines, width, dashes in ((_guide_lines(plan), 0.35, "[2 2] 0"), (_grid_lines(plan), 0.7, None)):
            if lines:
                shape = page.new_shape()
                for x0, y0, x1, y1 in lines:
                    shape.draw_line((x0 * MM_TO_PT, y0 * MM_TO_PT), (x1 * MM_TO_PT, y1 * MM_TO_PT))
                shape.finish(color=color, width=width, dashes=dashes, closePath=False)
                shape.commit()
        if not config.print_models:
            continue
        for role, shade in (("trace", config.shade), ("model", 1.0)):
            shape, drawn = page.new_shape(), False
            for cell in plan.cells:
                if cell.page != page_index or cell.role != role:
                    continue
                for stroke in _cell_strokes(plan, glyphs, cell):
                    shape.draw_polyline([tuple(p) for p in stroke * MM_TO_PT])
                    drawn = True
            if drawn:
                gray = 1.0 - shade
                shape.finish(
                    color=(gray, gray, gray),
                    width=config.cell_mm * _PEN_WIDTH * MM_TO_PT,
                    lineCap=1,
                    lineJoin=1,
                    closePath=False,
                )
                shape.commit()
    return doc


def machine_pages(plan: CopybookPlan, reader: HwFontReader, *, with_grid: bool) -> list[ComposedPage]:
    """Pages for the writing machine: the models, and the cell borders if wanted.

    A pen has one shade, so cells meant for tracing are left empty in practice mode.
    """
    glyphs = _Glyphs(reader)
    size, (ox, oy) = plan.config.cell_mm, plan.origin_mm
    pages = []
    for page_index in range(plan.page_count):
        page = ComposedPage(page_index=page_index, width_mm=PAGE_W_MM, height_mm=PAGE_H_MM, applied_rule_label="字帖")
        if with_grid:
            page.strokes += [
                StrokeItem(id=i, kind="rule", reversible=True, pts=list(line))
                for i, line in enumerate(_grid_lines(plan))
            ]
        for cell in plan.cells:
            if cell.page != page_index or (cell.role == "trace" and plan.config.mode == "practice"):
                continue
            strokes = _cell_strokes(plan, glyphs, cell)
            page.strokes += [
                StrokeItem(id=len(page.strokes) + i, pts=s.ravel().round(3).tolist()) for i, s in enumerate(strokes)
            ]
            if not strokes:
                x, y = ox + cell.col * size, oy + cell.row * size
                page.missing_glyphs.append(
                    MissingGlyphBox(
                        id=f"cb_{page_index}_{cell.row}_{cell.col}",
                        char=cell.char,
                        unicode_hex=f"U+{ord(cell.char):04X}",
                        page_index=page_index,
                        bbox_mm=[x, y, x + size, y + size],
                        context="字帖",
                    )
                )
        if page.strokes:
            pts = np.concatenate([np.asarray(s.pts) for s in page.strokes]).reshape(-1, 2)
            page.bbox = [*pts.min(axis=0).tolist(), *pts.max(axis=0).tolist()]
        pages.append(page)
    return pages
