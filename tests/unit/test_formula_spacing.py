"""Display formulas in horizontal reflow keep clear of the text, formulas and tables around them."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from hwfont_sdk.reader import HwFontReader
from inkcraft.api.schemas import ComposedPage, FormulaConfig, LayoutConfig, RuledConfig, TextConfig
from inkcraft.docparse.docir import (
    DocBlock,
    DocIR,
    DocPageInfo,
    DocSource,
    MathInline,
    TableCell,
    TableData,
    TextInline,
)
from inkcraft.layout.composer import compose_document

FONT = Path(__file__).resolve().parents[2] / "fonts" / "lin_kaishu.hwfont"
FORMULAS = [r"x=\frac{a+b}{c+y}", r"\sum_{i=1}^{n} \frac{i}{y}", r"\int_0^1 x^2 dx", "x+1=2"]


def _text(block_id: str, type_: str = "paragraph", **extra: int) -> DocBlock:
    return DocBlock(block_id=block_id, type=type_, inlines=[TextInline(text="山水中" * 16)], **extra)


def _formula(block_id: str, latex: str = FORMULAS[0]) -> DocBlock:
    return DocBlock(block_id=block_id, type="formula_block", latex=latex)


def _compose(blocks: list[DocBlock], style: str, pitch: float = 9.0, gap: float = -0.8, **text: float) -> list[ComposedPage]:
    for i, block in enumerate(blocks):
        block.reading_order = i
    doc = DocIR(
        doc_id="t",
        source=DocSource(type="text", filename="t.txt", sha256="0"),
        pages=[DocPageInfo(page_index=0)],
        blocks=blocks,
    )
    config = LayoutConfig(
        formula=FormulaConfig(line_spacing_mm=gap),
        text=TextConfig(ruled=RuledConfig(style=style, pitch_mm=pitch), **text),
    )
    with HwFontReader(FONT) as reader:
        return compose_document(doc, reader, config)


def _extent(page: ComposedPage, block_id: str) -> tuple[float, float]:
    y = np.concatenate([np.array(s.pts).reshape(-1, 2)[:, 1] for s in page.strokes if s.block_id == block_id])
    return float(y.min()), float(y.max())


def _gaps(page: ComposedPage, *block_ids: str) -> list[float]:
    spans = [_extent(page, b) for b in block_ids]
    return [below[0] - above[1] for above, below in zip(spans, spans[1:])]


@pytest.mark.parametrize("latex", FORMULAS)
@pytest.mark.parametrize(("style", "pitch"), [("none", 9.0), ("lines", 8.0), ("lines", 9.0), ("grid", 10.0)])
def test_formula_stands_clear_of_the_lines_around_it(style: str, pitch: float, latex: str) -> None:
    font = 0.68 * pitch
    page = _compose([_text("a"), _formula("f", latex), _text("b")], style, pitch, font_size_mm=font)[0]
    above, below = _gaps(page, "a", "f", "b")
    assert min(above, below) > 0.12 * font
    assert abs(above - below) < 0.5 * font  # about as far from the line above as from the line below


@pytest.mark.parametrize("style", ["none", "lines", "grid"])
def test_formula_keeps_clear_of_formulas_tables_headings_and_inline_formulas(style: str) -> None:
    table = DocBlock(
        block_id="t",
        type="table",
        table=TableData(rows=1, cols=1, cells=[TableCell(r=0, c=0, inlines=[TextInline(text="山水")])]),
    )
    inline = DocBlock(block_id="m", type="paragraph", inlines=[MathInline(latex=FORMULAS[0]), TextInline(text="山水")])
    blocks = [_formula("f1"), _formula("f2"), table, _formula("f3"), _text("h", "heading", level=1), _formula("f4"), inline]
    page = _compose(blocks, style)[0]
    assert min(_gaps(page, "f1", "f2", "t", "f3", "h", "f4", "m")) > 0.4


@pytest.mark.parametrize("style", ["none", "lines"])
def test_tightest_formula_spacing_does_not_push_formulas_into_each_other(style: str) -> None:
    page = _compose([_formula("f1"), _formula("f2"), _text("b")], style, gap=-6.0, paragraph_spacing_mm=0.0)[0]
    assert min(_gaps(page, "f1", "f2", "b")) > 0.4


@pytest.mark.parametrize("style", ["none", "lines", "grid"])
def test_formulas_stay_within_the_margins_across_pages(style: str) -> None:
    blocks = [b for i in range(14) for b in (_text(f"p{i}"), _formula(f"f{i}"))]
    pages = _compose(blocks, style)
    assert len(pages) > 1
    for page in pages:
        for box in page.placed_blocks:
            if box.block_type == "formula_block":
                assert box.bbox_mm[1] >= 22.0 - 0.41  # the default spacing pulls a formula up by 0.4 mm
                assert box.bbox_mm[3] <= 297.0 - 22.0 + 0.01
