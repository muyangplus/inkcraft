"""Vertical text and letter paper: reading order, punctuation, line breaking, bounds, and old data."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image
import pytest

from hwfont_sdk.reader import HwFontReader
from inkcraft.api.routes.layouts import _builtin_presets
from inkcraft.api.schemas import (
    ComposedPage,
    FallbackConfig,
    LayoutConfig,
    LayoutPreset,
    MarginsMM,
    PageConfig,
    PageRuleOverride,
    PageRulesConfig,
    PerturbConfig,
    RuledConfig,
    TextConfig,
    WritingRegion,
)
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
from inkcraft.docparse.service import build_demo_docir
from inkcraft.gcode.optimizer import optimize_page
from inkcraft.layout.composer import compose_document
from inkcraft.layout.perturb import scope_rng
from inkcraft.layout.shaper import NO_LINE_END, NO_LINE_START, shape_inlines
from inkcraft.layout.vertical_text import (
    ColumnStyle,
    column_rule_segments,
    measure_atoms,
    orient_atoms,
    take_column,
)
from inkcraft.writers.selector import VariantSelector

ROOT = Path(__file__).resolve().parents[2]
FONT = ROOT / "fonts" / "lin_kaishu.hwfont"
GOLDEN = ROOT / "tests" / "golden" / "horizontal_layouts.json"
PRESETS = {p.preset_id: p.config for p in _builtin_presets()}

# No jitter: positions can be compared exactly.
STILL = PerturbConfig(
    neatness=1.0,
    scale_jitter=0.0,
    slant_deg=0.0,
    baseline_wave_amp_mm=0.0,
    spacing_jitter=0.0,
    rotation_jitter_deg=0.0,
)


def _doc(*blocks: DocBlock) -> DocIR:
    for i, block in enumerate(blocks):
        block.reading_order = i
    return DocIR(
        doc_id="t",
        source=DocSource(type="text", filename="t.txt", sha256="0"),
        pages=[DocPageInfo(page_index=0)],
        blocks=list(blocks),
    )


def _para(text: str, block_id: str = "p", **extra: Any) -> DocBlock:
    return DocBlock(block_id=block_id, type="paragraph", inlines=[TextInline(text=text)], **extra)


def _table(rows: int = 3) -> DocBlock:
    cells = [TableCell(r=r, c=c, inlines=[TextInline(text="山水")]) for r in range(rows) for c in range(2)]
    return DocBlock(block_id="tbl", type="table", table=TableData(rows=rows, cols=2, cells=cells))


def _config(**text: Any) -> LayoutConfig:
    text = {"writing_direction": "vertical", "first_line_indent_chars": 0.0, "align": "left", **text}
    return LayoutConfig(text=TextConfig(**text), perturb=STILL, fallback=FallbackConfig(policy="box"))


def _compose(doc: DocIR, config: LayoutConfig) -> list[ComposedPage]:
    with HwFontReader(FONT) as reader:
        return compose_document(doc, reader, config)


def _boxes(page: ComposedPage, block_id: str | None = None) -> np.ndarray:
    """`[x0, y0, x1, y1]` of every stroke in writing order."""
    out = []
    for st in page.strokes:
        if block_id is None or st.block_id == block_id:
            pts = np.array(st.pts).reshape(-1, 2)
            out.append([*pts.min(axis=0), *pts.max(axis=0)])
    return np.array(out)


def _assert_inside(page: ComposedPage, margins: MarginsMM, tol: float = 0.011) -> None:
    boxes = _boxes(page)
    if len(boxes):
        assert boxes[:, 0].min() >= margins.left - tol
        assert boxes[:, 1].min() >= margins.top - tol
        assert boxes[:, 2].max() <= page.width_mm - margins.right + tol
        assert boxes[:, 3].max() <= page.height_mm - margins.bottom + tol


# -- reading order and pagination -------------------------------------------------------------


def test_columns_run_down_then_left_and_pages_restart_at_the_right() -> None:
    # "一" is a single flat stroke, so each stroke is one character.
    pages = _compose(_doc(_para("一" * 1500)), _config())
    assert len(pages) >= 2
    count = 0
    for page in pages:
        boxes = _boxes(page)
        count += len(boxes)
        cx, cy = 0.5 * (boxes[:, 0] + boxes[:, 2]), 0.5 * (boxes[:, 1] + boxes[:, 3])
        assert cx[0] == pytest.approx(210 - 20 - 4.5, abs=0.5)  # first column, 9 mm wide
        assert cy[0] < 22 + 6
        for i in range(1, len(boxes)):
            if abs(cx[i] - cx[i - 1]) < 1.0:
                assert cy[i] > cy[i - 1]
            else:  # next column
                assert cx[i - 1] - cx[i] == pytest.approx(9.0, abs=0.3)
                assert cy[i] < 22 + 6
        _assert_inside(page, MarginsMM())
    assert count == 1500


def test_same_input_gives_the_same_pages() -> None:
    doc = build_demo_docir()
    config = PRESETS["letter_vertical"]
    assert _compose(doc, config) == _compose(doc, config)


def test_optimizer_keeps_reading_order_for_the_letter_preset() -> None:
    config = PRESETS["letter_vertical"]
    assert config.optimize.travel == "greedy_2opt"
    page = _compose(_doc(_para("山水一日三人" * 60)), config)[0]
    optimized = optimize_page(page, config.optimize)
    first = [(s.pts[0], s.pts[1]) for s in optimized.strokes]
    columns = [round((189 - x) // 12) for x, _ in first]
    assert columns == sorted(columns)


def test_paragraph_gap_indent_alignment_and_heading() -> None:
    doc = _doc(
        DocBlock(block_id="h", type="heading", level=1, inlines=[TextInline(text="山水")]),
        _para("一一一", "a"),
        _para("一一一", "b"),
    )
    page = _compose(doc, _config(first_line_indent_chars=2.0, paragraph_spacing_mm=5.0))[0]
    heading, a, b = (_boxes(page, k) for k in ("h", "a", "b"))
    assert 0.5 * (heading[:, 1].min() + heading[:, 3].max()) == pytest.approx(148.5, abs=2.0)
    assert heading[:, 0].min() > a[:, 2].max() > b[:, 2].max()
    assert a[0, 0] - b[0, 0] == pytest.approx(9.0 + 5.0, abs=0.1)
    assert a[0, 1] == pytest.approx(22 + 2 * 6.0 + 3.0, abs=0.5)  # two characters down, stroke in the middle

    bottom = _compose(_doc(_para("一一一")), _config(align="right"))[0]
    assert _boxes(bottom)[-1, 3] == pytest.approx(297 - 22 - 3.0, abs=0.8)


def test_columns_per_page_and_characters_per_column() -> None:
    config = _config(lines_per_page=10, chars_per_line=20, auto_font_size=True)
    pages = _compose(_doc(_para("一" * 250)), config)
    boxes = _boxes(pages[0])
    assert len(boxes) == 200
    assert len({round(x) for x in 0.5 * (boxes[:, 0] + boxes[:, 2])}) == 10


def test_page_rules_change_font_and_margins_between_pages() -> None:
    config = _config()
    second = MarginsMM(top=50, right=40, bottom=30, left=40)
    config.page_rules = PageRulesConfig(
        strategy="first_and_rest", rest_pages=PageRuleOverride(margins_mm=second, font_size_mm=9.0)
    )
    pages = _compose(_doc(_para("山水一日" * 300)), config)
    _assert_inside(pages[0], MarginsMM())
    for page in pages[1:]:
        _assert_inside(page, second)
    width = lambda p: np.median(_boxes(p)[:, 2] - _boxes(p)[:, 0])  # noqa: E731
    assert width(pages[1]) == pytest.approx(1.5 * width(pages[0]), rel=0.05)


def test_body_regions_are_filled_in_order_and_fields_stay_horizontal() -> None:
    config = _config()
    config.regions = [
        WritingRegion(region_id="r", role="body", page_scope="all", order=0, x_mm=110, y_mm=40, width_mm=40, height_mm=60),
        WritingRegion(region_id="l", role="body", page_scope="all", order=1, x_mm=30, y_mm=40, width_mm=40, height_mm=60),
        WritingRegion(region_id="f", text="山水", x_mm=20, y_mm=260, width_mm=80, height_mm=12),
    ]
    page = _compose(_doc(_para("一" * 60)), config)[0]
    boxes = _boxes(page, "p")
    in_right = (boxes[:, 0] >= 110) & (boxes[:, 2] <= 150)
    in_left = (boxes[:, 0] >= 30) & (boxes[:, 2] <= 70)
    assert (in_right | in_left).all() and in_right[0] and in_left[-1]
    assert (np.diff(in_left.astype(int)) >= 0).all()
    field = _boxes(page, "region:f")
    assert field[:, 2].max() - field[:, 0].min() > 1.3 * (field[:, 3].max() - field[:, 1].min())


# -- punctuation, rotation, line breaking -------------------------------------------------------


def _single(text: str, **kw: Any) -> tuple[np.ndarray, float]:
    """Ink boxes of one short column and the x of its axis."""
    page = _compose(_doc(_para(text)), _config(**kw))[0]
    return _boxes(page), 210 - 20 - 4.5


def test_chinese_characters_are_not_rotated() -> None:
    boxes, axis = _single("一")
    assert boxes[0, 2] - boxes[0, 0] > 5 * (boxes[0, 3] - boxes[0, 1])
    assert 0.5 * (boxes[0, 0] + boxes[0, 2]) == pytest.approx(axis, abs=0.3)


@pytest.mark.parametrize("mark", list("，。、；：") + [","])
def test_commas_and_stops_move_to_the_upper_right(mark: str) -> None:
    boxes, axis = _single(f"一{mark}一")
    dots = boxes[1:-1]
    assert dots[:, 0].min() > axis
    assert dots[:, 2].max() <= axis + 3.0
    above, below = dots[:, 1].min() - boxes[0, 3], boxes[-1, 1] - dots[:, 3].max()
    assert 0 < above and 0 < below
    # The mark hangs below the character before it: near the top of its own cell.
    assert dots[:, 1].min() - (22 + 6.3) < 1.0


@pytest.mark.parametrize("mark", ["—", "…"])
def test_dashes_and_ellipses_run_down_the_column(mark: str) -> None:
    boxes, axis = _single(mark)
    assert boxes[:, 3].max() - boxes[:, 1].min() > 3 * (boxes[:, 2].max() - boxes[:, 0].min())
    assert 0.5 * (boxes[:, 0].min() + boxes[:, 2].max()) == pytest.approx(axis, abs=0.3)


@pytest.mark.parametrize("pair", ["（）", "《》"])
def test_brackets_are_rotated(pair: str) -> None:
    boxes, axis = _single(pair)
    assert boxes[:, 1].min() >= 22 and boxes[:, 3].max() > boxes[:, 1].min()
    assert ((boxes[:, 0] < axis) & (boxes[:, 2] > axis)).all()  # centered on the column
    page = _compose(_doc(_para(pair)), _config())[0]
    first, last = page.strokes[0].pts, page.strokes[-1].pts
    mid = lambda pts: pts[1::2][len(pts) // 4]  # noqa: E731
    # The opening mark points up, the closing one points down.
    assert mid(first) < min(first[1], first[-1])
    assert mid(last) > max(last[1], last[-1])


@pytest.mark.parametrize("text", ["“一”", "‘一’", "『一』", "「一」"])
def test_quotes_become_vertical_corner_brackets_even_if_the_writer_lacks_them(text: str) -> None:
    page = _compose(_doc(_para(text)), _config())[0]
    assert len(page.strokes) == 3
    assert page.missing_glyphs == []
    boxes = _boxes(page)
    axis = 210 - 20 - 4.5
    assert boxes[0, 2] > axis + 1.5  # ﹁ / ﹃: corner at the upper right
    assert boxes[-1, 0] < axis - 1.5  # ﹂ / ﹄: corner at the lower left


def _oriented(text: str) -> list[tuple[str, str]]:
    with HwFontReader(FONT) as reader:
        selector = VariantSelector(reader, fallback_policy="box")
        rng = scope_rng(1, "t")
        atoms = shape_inlines(
            [TextInline(text=text)],
            selector,
            font_size_mm=6.0,
            char_spacing=0.0,
            formula_scale=1.0,
            max_width_mm=200.0,
            perturb_cfg=STILL,
            rng=rng,
        )
        return [(a.atom.text, a.mode) for a in orient_atoms(atoms, selector, rng)]


def test_latin_words_rotate_and_short_numbers_stand_upright() -> None:
    assert _oriented("年5月12日2026年A4纸") == [
        ("年", "upright"),
        ("5", "number"),
        ("月", "upright"),
        ("12", "number"),
        ("日", "upright"),
        ("2026", "rotated"),
        ("年", "upright"),
        ("A4", "rotated"),
        ("纸", "upright"),
    ]
    assert dict(_oriented("占12%的"))["12"] == "rotated"  # stays in one run with the sign
    assert dict(_oriented("it’s"))["’"] == "rotated"  # an apostrophe is not a quotation mark


def test_rotated_word_reads_downwards_and_number_fits_one_cell() -> None:
    boxes, axis = _single("Hill")
    assert boxes[:, 3].max() - boxes[:, 1].min() > 1.5 * (boxes[:, 2].max() - boxes[:, 0].min())
    page = _compose(_doc(_para("L")), _config())[0]
    pts = np.array([v for s in page.strokes for v in s.pts]).reshape(-1, 2)
    # "L" turned clockwise: the long stem lies along the column, the foot points down on the left.
    assert pts[pts[:, 0] < axis - 1.0][:, 1].max() > pts[pts[:, 0] > axis + 1.0][:, 1].max() + 0.5

    number, axis = _single("12")
    assert number[:, 2].max() - number[:, 0].min() <= 6.0
    assert number[:, 3].max() - number[:, 1].min() <= 6.0
    assert 0.5 * (number[:, 0].min() + number[:, 2].max()) == pytest.approx(axis, abs=0.8)


@pytest.mark.parametrize("grid", [None, 7.0])
def test_no_column_breaks_the_line_start_and_line_end_rules(grid: float | None) -> None:
    text = "山水，（一日）。《三人》“大小”；年——月……日！“山”，‘水’？" * 12
    style = ColumnStyle(
        font_mm=6.0, scale_x=1.0, scale_y=1.0, char_spacing=0.0, cell_mm=grid, units_per_em=1000.0, baseline_u=800.0
    )
    with HwFontReader(FONT) as reader:
        selector = VariantSelector(reader, fallback_policy="box")
        rng = scope_rng(1, "t")
        atoms = shape_inlines(
            [TextInline(text=text)],
            selector,
            font_size_mm=6.0,
            char_spacing=0.0,
            formula_scale=1.0,
            max_width_mm=100.0,
            perturb_cfg=STILL,
            rng=rng,
        )
        for length in np.arange(40.0, 90.0, 1.7):
            items = orient_atoms(atoms, selector, rng)
            measure_atoms(items, style, selector, max_length_mm=length)
            written, i = "", 0
            while i < len(items):
                column, nxt = take_column(items, i, length, style)
                assert nxt > i
                chars = "".join(it.atom.text for it in column.items)
                assert column.natural_mm <= length + 1e-6
                assert chars[0] not in NO_LINE_START, (length, chars)
                assert column.is_last or chars[-1] not in NO_LINE_END, (length, chars)
                written, i = written + chars, nxt
            assert written == text


def test_words_longer_than_a_column_are_split_without_loss() -> None:
    config = _config()
    config.page.margins_mm = MarginsMM(top=120, right=20, bottom=120, left=20)
    page = _compose(_doc(_para("l" * 100)), config)[0]
    assert len(page.strokes) == 100
    _assert_inside(page, config.page.margins_mm)


# -- content that does not follow the columns ---------------------------------------------------


def _image_block(tmp_path: Path, **extra: Any) -> DocBlock:
    path = tmp_path / "box.png"
    img = Image.new("L", (200, 100), 255)
    img.paste(0, (40, 20, 160, 80))
    img.save(path)
    return DocBlock(block_id="fig", type="figure", image_path=str(path), **extra)


def _placed(page: ComposedPage, block_type: str) -> list[list[float]]:
    return [b.bbox_mm for b in page.placed_blocks if b.block_type == block_type]


def test_formulas_rotate_and_tables_and_figures_stay_upright_without_overlap(tmp_path: Path) -> None:
    doc = _doc(
        _para("山水一日" * 20, "before"),
        DocBlock(block_id="f", type="formula_block", latex=r"\int_0^1 x^2 dx = \frac{1}{3}"),
        DocBlock(
            block_id="m",
            type="paragraph",
            inlines=[TextInline(text="山水"), MathInline(latex=r"\frac{a+b}{c}"), TextInline(text="一日")],
        ),
        _table(),
        _para("山水一日" * 60, "after_table"),
        _image_block(tmp_path, image_width_mm=80, image_height_mm=40),
        _para("山水一日" * 150, "after_figure"),
    )
    pages = _compose(doc, _config())
    seen = set()
    for page in pages:
        _assert_inside(page, MarginsMM())
        seen |= {b.block_type for b in page.placed_blocks}
        for x0, y0, x1, y1 in _placed(page, "formula_block"):
            assert y1 - y0 > x1 - x0  # runs down the column
        uprights = _placed(page, "table") + _placed(page, "figure")
        for block_type in ("table", "figure"):
            for x0, y0, x1, y1 in _placed(page, block_type):
                assert x1 - x0 > y1 - y0
                assert y0 == pytest.approx(22.0)
        text = np.concatenate([_boxes(page, b) for b in ("before", "f", "m", "after_table", "after_figure")
                               if len(_boxes(page, b))] or [np.empty((0, 4))])
        for x0, y0, x1, y1 in uprights:
            overlaps = (text[:, 0] < x1) & (text[:, 2] > x0) & (text[:, 1] < y1) & (text[:, 3] > y0)
            assert not overlaps.any()
    assert {"formula_block", "formula_inline", "table", "figure", "paragraph"} <= seen
    figure_page = next(p for p in pages if _placed(p, "figure"))
    assert any(s.block_id == "fig" for s in figure_page.strokes)
    # Every character is written exactly once: 山水一日 has a fixed number of strokes.
    per_group = len(_compose(_doc(_para("山水一日")), _config())[0].strokes)
    written = sum(s.block_id.startswith(("before", "after")) for p in pages for s in p.strokes)
    assert written == per_group * 230


def test_table_taller_than_the_page_is_shrunk_to_fit() -> None:
    pages = _compose(_doc(_para("山水"), _table(rows=80)), _config())
    page = next(p for p in pages if _placed(p, "table"))
    _assert_inside(page, MarginsMM())
    assert _placed(page, "table")[0][3] <= 297 - 22 + 0.01


def test_table_caption_stays_on_the_page_of_its_table() -> None:
    caption = DocBlock(block_id="cap", type="caption", inlines=[TextInline(text="表1 山水")])
    pages = _compose(_doc(_para("山水一日" * 80), caption, _table()), _config())
    page = next(p for p in pages if _placed(p, "table"))
    assert _placed(page, "caption")
    assert _placed(page, "caption")[0][0] >= _placed(page, "table")[0][2] - 0.01


def test_text_flows_around_a_floating_image(tmp_path: Path) -> None:
    box = [120.0, 100.0, 180.0, 160.0]
    figure = _image_block(tmp_path, placement="float", float_box_mm=box)
    page = _compose(_doc(figure, _para("山水一日" * 120)), _config())[0]
    text = _boxes(page, "p")
    hit = (text[:, 0] < box[2]) & (text[:, 2] > box[0]) & (text[:, 1] < box[3]) & (text[:, 3] > box[1])
    assert not hit.any()
    assert _placed(page, "figure") == [box]


@pytest.mark.parametrize("neatness", [0.0, 0.72])
@pytest.mark.parametrize(
    "text",
    [
        {"font_size_mm": 7.0},
        {"font_size_mm": 20.0, "line_spacing": -0.4},
        {"ruled": RuledConfig(style="lines", pitch_mm=9.0, draw=True)},
        {"ruled": RuledConfig(style="grid", pitch_mm=9.0, draw=True)},
        {"char_scale_x": 1.6, "char_scale_y": 0.7, "align": "justify"},
        {"char_spacing": -0.3, "align": "center"},
    ],
)
def test_nothing_leaves_the_margins(neatness: float, text: dict[str, Any]) -> None:
    margins = MarginsMM(top=15, right=11, bottom=17, left=13)
    config = LayoutConfig(
        page=PageConfig(size="A5", width_mm=148, height_mm=210, margins_mm=margins),
        text=TextConfig(writing_direction="vertical", **text),
        perturb=PerturbConfig(neatness=neatness, slant_deg=8.0, baseline_wave_amp_mm=1.5),
        fallback=FallbackConfig(policy="box"),
    )
    for page in _compose(build_demo_docir(), config):
        _assert_inside(page, margins)


def test_missing_characters_are_reported_where_they_would_stand() -> None:
    config = _config()
    config.fallback = FallbackConfig(policy="blank")
    page = _compose(_doc(_para("一龘一")), config)[0]
    (box,) = page.missing_glyphs
    first, last = _boxes(page)
    assert box.char == "龘" and box.context == "一【龘】一"
    assert first[3] < box.bbox_mm[1] < box.bbox_mm[3] < last[1] + 3.0


# -- letter paper -------------------------------------------------------------------------------


def test_column_rules_match_the_columns() -> None:
    config = PRESETS["letter_vertical"]
    m, pitch = config.page.margins_mm, config.text.ruled.pitch_mm
    area = (m.left, m.top, 210 - m.right, 297 - m.bottom)
    rules = sorted({s[0] for s in column_rule_segments(area, "lines", pitch, None) if s[0] == s[2]})
    assert rules == pytest.approx([m.left + k * pitch for k in range(15)])  # the margins hold 14 columns

    doc = _doc(
        DocBlock(block_id="h", type="heading", level=1, inlines=[TextInline(text="山水")]),
        *(_para("山水一日三人，Hill。" * 20, f"p{i}") for i in range(4)),
    )
    for page in _compose(doc, config):
        boxes = _boxes(page)
        for x in rules:  # no stroke touches a rule
            assert not ((boxes[:, 0] < x - 0.02) & (boxes[:, 2] > x + 0.02)).any()
        assert all(s.kind != "rule" for s in page.strokes)


def test_horizontal_letter_text_stays_between_its_lines() -> None:
    config = PRESETS["letter_horizontal"].model_copy(deep=True)
    config.perturb = STILL
    m = config.page.margins_mm
    assert (297 - m.top - m.bottom) % config.text.ruled.pitch_mm == 0
    page = _compose(_doc(_para("山水一日三人" * 60)), config)[0]
    boxes = _boxes(page)
    for y in np.arange(m.top, 297 - m.bottom + 1, config.text.ruled.pitch_mm):
        assert not ((boxes[:, 1] < y) & (boxes[:, 3] > y)).any()


@pytest.mark.parametrize("preset", ["letter_vertical", "letter_horizontal"])
def test_machine_draws_the_rules_only_when_asked(preset: str) -> None:
    config = PRESETS[preset].model_copy(deep=True)
    assert config.text.ruled.draw is False
    doc = _doc(_para("山水"))
    assert not any(s.kind == "rule" for s in _compose(doc, config)[0].strokes)
    config.text.ruled.draw = True
    rules = [s for s in _compose(doc, config)[0].strokes if s.kind == "rule"]
    # 15 column rules and two edges, or one line below each of the 24 rows.
    assert len(rules) == (17 if preset == "letter_vertical" else 24)


# -- old data and horizontal text -----------------------------------------------------------------


def test_data_without_a_direction_is_horizontal() -> None:
    raw = LayoutConfig().model_dump()
    del raw["text"]["writing_direction"]
    assert LayoutConfig.model_validate(raw).text.writing_direction == "horizontal"
    preset = {"preset_id": "old", "name": "旧预设", "description": "", "config": raw}
    assert LayoutPreset.model_validate(preset).config.text.writing_direction == "horizontal"
    assert LayoutConfig.model_validate({}).text.writing_direction == "horizontal"


def test_overlay_mode_ignores_the_direction() -> None:
    doc = build_demo_docir()
    plain = _compose(doc, LayoutConfig(mode="overlay"))
    vertical = _compose(doc, LayoutConfig(mode="overlay", text=TextConfig(writing_direction="vertical")))
    assert plain == vertical


def _horizontal_summary(preset: str) -> list[dict[str, Any]]:
    config = PRESETS[preset].model_copy(deep=True)
    config.emphasis.bold = False  # the demo has bold headings, which were written plainly then
    out = []
    for page in _compose(build_demo_docir(), config):
        out.append(
            {
                "bbox": page.bbox,
                "draw_mm": page.stats.draw_mm,
                "strokes": len(page.strokes),
                "starts": [s.pts[:2] for s in page.strokes[::25]],
            }
        )
    return out


def test_horizontal_layouts_are_unchanged() -> None:
    """Pinned before vertical text was added; INKCRAFT_UPDATE_GOLDEN=1 rewrites it after an intended change."""
    names = ["standard_a4", "lined_8mm", "composition_grid", "overlay_exam"]
    current = {name: _horizontal_summary(name) for name in names}
    if os.environ.get("INKCRAFT_UPDATE_GOLDEN") == "1":
        GOLDEN.write_text(json.dumps(current, separators=(",", ":")) + "\n", encoding="utf-8")
    pinned = json.loads(GOLDEN.read_text(encoding="utf-8"))
    for name in names:
        assert len(current[name]) == len(pinned[name]), name
        for page, old in zip(current[name], pinned[name]):
            assert page["strokes"] == old["strokes"], name
            assert page["draw_mm"] == pytest.approx(old["draw_mm"], abs=0.5), name
            assert np.allclose(page["bbox"], old["bbox"], atol=0.02), name
            assert np.allclose(page["starts"], old["starts"], atol=0.02), name
