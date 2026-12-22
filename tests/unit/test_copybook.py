from __future__ import annotations

from pathlib import Path
from typing import Any, Iterator

import numpy as np
import pytest

from hwfont_sdk import HwFontReader
from inkcraft.layout.copybook import (
    PAGE_H_MM,
    PAGE_W_MM,
    CopybookConfig,
    machine_pages,
    plan_copybook,
    render_pdf,
)
from supplement_helpers import make_font


def _plan(text: str, **config: Any):
    return plan_copybook(CopybookConfig(text=text, **config))


@pytest.fixture
def reader(tmp_path: Path) -> Iterator[HwFontReader]:
    with HwFontReader(make_font(tmp_path / "a.hwfont", "永和九年，")) as r:
        yield r


def test_practice_gives_every_character_one_row() -> None:
    plan = _plan("永和，永 九\n", cell_mm=15, traces=2)
    assert (plan.cols, plan.rows, plan.page_count) == (12, 17, 1)
    rows = {}
    for c in plan.cells:
        rows.setdefault(c.row, []).append((c.col, c.char, c.role))
    assert rows == {
        i: [(0, ch, "model"), (1, ch, "trace"), (2, ch, "trace")] for i, ch in enumerate("永和九")
    }


def test_traces_never_run_past_the_row() -> None:
    plan = _plan("永", cell_mm=40, traces=20)
    assert plan.cols == 4
    assert [c.col for c in plan.cells] == [0, 1, 2, 3]


@pytest.mark.parametrize(("blank_rows", "rows"), [(False, [0, 1, 2]), (True, [0, 2, 4])])
def test_copying_follows_the_text(blank_rows: bool, rows: list[int]) -> None:
    plan = _plan("永和九年永和\n\n九， 年", mode="copy", cell_mm=40, blank_rows=blank_rows)
    placed = {(c.row, c.col): c.char for c in plan.cells}
    a, b, c = rows
    assert placed == {
        (a, 0): "永", (a, 1): "和", (a, 2): "九", (a, 3): "年",
        (b, 0): "永", (b, 1): "和",
        (c, 0): "九", (c, 1): "，", (c, 3): "年",
    }  # fmt: skip


def test_pages_are_split_between_rows() -> None:
    chars = "".join(chr(0x4E00 + i) for i in range(20))
    plan = _plan(chars, cell_mm=30)
    assert (plan.rows, plan.page_count) == (8, 3)
    assert [sum(c.page == p and c.role == "model" for c in plan.cells) for p in range(3)] == [8, 8, 4]
    # With seven rows and a blank row under each, the last row stays unused
    plan = _plan("永" * 4 * 4, mode="copy", cell_mm=38, blank_rows=True)
    assert (plan.rows, plan.page_count) == (7, 2)


@pytest.mark.parametrize("text", ["", " \n ", "，。"])
def test_nothing_to_practise(text: str) -> None:
    with pytest.raises(ValueError, match="没有可以写进格子的字"):
        _plan(text)


def test_too_many_pages() -> None:
    with pytest.raises(ValueError, match="超过 100 页"):
        _plan("永\n" * 700, mode="copy", cell_mm=40)


def test_missing_characters_stay_empty(reader: HwFontReader) -> None:
    plan = _plan("永国和国中", mode="copy")
    assert plan.missing(reader) == [("国", 2), ("中", 1)]
    (page,) = machine_pages(plan, reader, with_grid=False)
    assert len(page.strokes) == 2
    assert [m.char for m in page.missing_glyphs] == ["国", "国", "中"]
    with render_pdf(plan, reader) as doc:
        assert doc[0].get_fonts() == []  # no other font stands in for them
    assert _plan("永国", traces=5).missing(reader) == [("国", 1)]


def _ink(doc: Any, gray: float) -> list[Any]:
    return [d for d in doc[0].get_drawings() if d["color"] and np.allclose(d["color"], gray, atol=0.01)]


@pytest.mark.parametrize("grid", ["tian", "mi", "square"])
def test_pdf_is_vector_a4_with_models_inside_their_cells(reader: HwFontReader, grid: Any) -> None:
    plan = _plan("永国", grid=grid, shade=0.4, traces=2)
    with render_pdf(plan, reader) as doc:
        assert doc[0].get_images() == []
        assert (round(doc[0].rect.width), round(doc[0].rect.height)) == (595, 842)
        (model,), (traces,) = _ink(doc, 0.0), _ink(doc, 0.6)
        size, (ox, oy) = plan.config.cell_mm, plan.origin_mm
        for drawing, (first, last) in ((model, (0, 0)), (traces, (1, 2))):
            x0, y0, x1, y1 = (v * 25.4 / 72 for v in drawing["rect"])
            assert ox + first * size < x0 < x1 < ox + (last + 1) * size
            assert oy < y0 < y1 < oy + size
        dashed = [d for d in doc[0].get_drawings() if d["dashes"] != "[] 0"]
        assert len(dashed) == (0 if grid == "square" else 1)


def test_only_the_grid(reader: HwFontReader) -> None:
    with render_pdf(_plan("永", print_models=False), reader) as doc:
        assert _ink(doc, 0.0) == []
        assert doc[0].get_drawings()


def test_machine_writes_models_but_no_traces(reader: HwFontReader) -> None:
    plan = _plan("永和", traces=4)
    (page,) = machine_pages(plan, reader, with_grid=False)
    assert len(page.strokes) == 2
    (framed,) = machine_pages(plan, reader, with_grid=True)
    assert [s.kind for s in framed.strokes].count("rule") == plan.rows + plan.cols + 2
    assert len({s.id for s in framed.strokes}) == len(framed.strokes)
    x0, y0, x1, y1 = framed.bbox
    assert 0 < x0 < x1 < PAGE_W_MM and 0 < y0 < y1 < PAGE_H_MM


def test_machine_and_print_use_the_same_place(reader: HwFontReader) -> None:
    plan = _plan("永和", traces=0)
    (page,) = machine_pages(plan, reader, with_grid=False)
    with render_pdf(plan, reader) as doc:
        (model,) = _ink(doc, 0.0)
        pen = model["width"] / 2
        rect = np.array(model["rect"]) + [pen, pen, -pen, -pen] if model["rect"].width > 0 else None
    assert rect is not None
    assert np.allclose(np.array(page.bbox) * 72 / 25.4, rect, atol=pen + 0.1)
