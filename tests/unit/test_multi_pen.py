"""Multi-colour writing: pen assignment, grouping, compiled runs, and exports."""

from __future__ import annotations

from pydantic import ValidationError
import pytest

from inkcraft.api.schemas import (
    ComposedPage,
    InkConfig,
    InkPen,
    LayoutConfig,
    MachineProfile,
    OptimizeConfig,
    RuledConfig,
    StrokeItem,
    TextConfig,
    Vec2,
    WritingRegion,
)
from inkcraft.docparse.docir import DocBlock, DocIR, DocSource, TableCell, TableData, TextInline
from inkcraft.docparse.service import build_demo_docir
from inkcraft.gcode.compiler import compile_page_gcode, page_stroke_count, page_stroke_pens
from inkcraft.gcode.optimizer import optimize_page
from inkcraft.gcode.pens import layout_pens
from inkcraft.grbl.resume import locate_resume_point
from inkcraft.layout.composer import compose_document
from inkcraft.layout.export import export_page_f32, export_page_json

PROFILE = MachineProfile(pen_change_pos_mm=Vec2(x=12.0, y=8.0))


def _s(i: int, x: float, y: float, pen: int = 0, *, reversible: bool = False) -> StrokeItem:
    return StrokeItem(id=i, block_id="b", pts=[x, y, x + 4.0, y], pen=pen, reversible=reversible)


def _page(strokes: list[StrokeItem], index: int = 0) -> ComposedPage:
    return ComposedPage(page_index=index, width_mm=210, height_mm=297, strokes=strokes)


def _runs(pens: list[int]) -> list[int]:
    return [p for i, p in enumerate(pens) if i == 0 or pens[i - 1] != p]


@pytest.mark.parametrize("mode", ["reflow", "overlay"])
def test_disabled_ink_changes_nothing(mode: str) -> None:
    doc = build_demo_docir("d")
    plain = LayoutConfig(mode=mode)  # type: ignore[arg-type]
    off = plain.model_copy(update={"ink": InkConfig(enabled=False, text_pen="red", heading_pen="blue")})
    for a, b in zip(compose_document(doc, None, plain), compose_document(doc, None, off), strict=True):
        assert a == b and {s.pen for s in b.strokes} <= {0}
        opt = optimize_page(b, off.optimize, profile=PROFILE)
        gcode = compile_page_gcode(opt, PROFILE, validate_bounds=False)
        assert len(gcode.pen_runs) <= 1 and "M0" not in gcode.to_download_text([])
        assert gcode.to_download_text([]) == gcode.to_text()


def test_pen_ids_must_be_unique_and_one_to_six() -> None:
    with pytest.raises(ValidationError):
        InkConfig(pens=[InkPen(pen_id="a"), InkPen(pen_id="a")])
    with pytest.raises(ValidationError):
        InkConfig(pens=[])
    with pytest.raises(ValidationError):
        InkConfig(pens=[InkPen(pen_id=str(i)) for i in range(7)])
    with pytest.raises(ValidationError):
        InkPen(pen_id="a", color="red")


def _doc() -> DocIR:
    def text(block_id: str, kind: str, words: str) -> DocBlock:
        return DocBlock(block_id=block_id, type=kind, inlines=[TextInline(text=words)])  # type: ignore[arg-type]

    table = TableData(rows=1, cols=1, cells=[TableCell(r=0, c=0, inlines=[TextInline(text="12")])])
    return DocIR(
        doc_id="d",
        source=DocSource(type="text", filename="t", sha256="0"),
        blocks=[
            text("h", "heading", "ABC"),
            text("p", "paragraph", "hello"),
            DocBlock(block_id="f", type="formula_block", latex="x+1"),
            DocBlock(block_id="t", type="table", table=table),
            text("c", "caption", "abc"),
        ],
    )


def _ink(**rules: str) -> InkConfig:
    pens = [InkPen(pen_id=p) for p in ("k", "r", "b", "g", "y", "v")]
    return InkConfig(enabled=True, pens=pens, **rules)


def _config(**update: object) -> LayoutConfig:
    base = LayoutConfig(text=TextConfig(ruled=RuledConfig(style="lines", draw=True)))
    base.fallback.policy = "builtin_single_line"
    return base.model_copy(update=update)


def test_content_types_choose_their_pen() -> None:
    ink = _ink(heading_pen="r", formula_pen="b", table_line_pen="g", caption_pen="y", ruled_pen="v", text_pen="gone")
    [page] = compose_document(_doc(), None, _config(ink=ink))
    seen: dict[tuple[str, str, bool], set[int]] = {}
    for s in page.strokes:
        seen.setdefault((s.block_id, s.kind, s.reversible), set()).add(s.pen)
    assert seen[("h", "text", False)] == {1}
    assert seen[("p", "text", False)] == {0}, "an unknown pen means the first one"
    assert seen[("f", "formula", False)] == {2}
    assert seen[("t", "table", True)] == {3} and seen[("t", "table", False)] == {0}
    assert seen[("c", "text", False)] == {4}
    assert {p for (_, kind, _), pens in seen.items() if kind == "rule" for p in pens} == {5}


def test_region_pen_wins_over_content_rules() -> None:
    field = WritingRegion(region_id="n", text="abc", pen_id="b", x_mm=120, y_mm=5, width_mm=60, height_mm=12)
    body = WritingRegion(
        region_id="m", role="body", pen_id="g", page_scope="all", x_mm=20, y_mm=40, width_mm=150, height_mm=200
    )
    ink = _ink(heading_pen="r", ruled_pen="v")
    [page] = compose_document(_doc(), None, _config(ink=ink, regions=[field, body]))
    by_block: dict[str, set[int]] = {}
    for s in page.strokes:
        by_block.setdefault(s.block_id, set()).add(s.pen)
    assert by_block["region:n"] == {2}
    assert by_block["h"] == by_block["p"] == by_block["t"] == {3}
    assert by_block["page-rule"] == {5}, "ruled lines belong to the page, not to the region"


@pytest.mark.parametrize("travel", ["min_time", "greedy_2opt", "none"])
def test_strokes_of_a_pen_stay_together_and_odd_pages_go_backwards(travel: str) -> None:
    strokes = [_s(i, 20 + 9 * (i % 5), 20 + 7 * i, pen=i % 3, reversible=i % 2 == 0) for i in range(15)]
    cfg = OptimizeConfig(travel=travel)  # type: ignore[arg-type]
    for index, order in ((0, [0, 1, 2]), (1, [2, 1, 0]), (2, [0, 1, 2])):
        out = optimize_page(_page(strokes, index), cfg, profile=PROFILE).strokes
        assert _runs([s.pen for s in out]) == order
        assert [s.id for s in out] == list(range(len(out)))


@pytest.mark.parametrize("travel", ["min_time", "greedy_2opt", "none"])
def test_touching_strokes_of_two_pens_are_never_joined(travel: str) -> None:
    page = _page([_s(0, 20, 20, 0, reversible=True), _s(1, 24, 20, 1, reversible=True)])
    out = optimize_page(page, OptimizeConfig(travel=travel), profile=PROFILE)  # type: ignore[arg-type]
    assert [s.pen for s in out.strokes] == [0, 1]
    assert page_stroke_pens(page) == [0, 1]
    compiled = compile_page_gcode(page, PROFILE)
    assert len(compiled.stroke_to_line) == 2 == page_stroke_count(page)
    same_pen = _page([_s(0, 20, 20), _s(1, 24, 20)])
    assert page_stroke_count(same_pen) == 1


def test_compiled_runs_cover_the_page_and_end_at_the_pen_change_position() -> None:
    page = _page([_s(0, 20, 20), _s(1, 24, 20), _s(2, 50, 50), _s(3, 60, 60, 1), _s(4, 70, 70, 2)])
    c = compile_page_gcode(page, PROFILE)
    assert len(c.stroke_to_line) == page_stroke_count(page) == 4
    assert [(r.pen, r.first_stroke) for r in c.pen_runs] == [(0, 0), (1, 2), (2, 3)]
    assert c.pen_runs[-1].end_line == len(c.lines)
    for run, following in zip(c.pen_runs, c.pen_runs[1:]):
        assert run.end_line == c.stroke_to_line[following.first_stroke]
        assert c.lines[run.end_line - 2 : run.end_line] == ["M5", "G0 X12 Y8 F5000"]
        assert c.line_to_stroke[run.end_line - 1] == following.first_stroke - 1
    assert "M0" not in c.lines


def test_breakpoint_around_a_pen_change_never_skips_the_next_pen() -> None:
    c = compile_page_gcode(_page([_s(0, 20, 20), _s(1, 60, 60, 1)]), PROFILE)
    last = c.pen_runs[0].end_line - 1

    def at(x: float, y: float) -> int:
        return locate_resume_point(c, last, (x, y), start_line=0, planner_blocks=15)[0]

    assert at(12.0, 8.0) == 1  # arrived: go on with the next pen
    assert at(18.0, 14.0) == 0  # on the way: the last stroke is drawn once more


def test_download_stops_for_every_pen() -> None:
    c = compile_page_gcode(_page([_s(0, 20, 20), _s(1, 60, 60, 1)]), PROFILE)
    text = c.to_download_text(["#111111", "#C62828"])
    assert text.isascii()
    lines = text.splitlines()
    i = lines.index("M0")
    assert lines[0] == "(start with pen 1 #111111)" and lines[i - 1] == "(change to pen 2 #C62828)"
    assert lines[i - 2] == "G0 X12 Y8 F5000" and lines.count("M0") == 1
    assert [ln for ln in lines if ln != "M0" and not ln.startswith("(")] == c.lines


def test_exports_carry_the_pens() -> None:
    page = _page([_s(0, 20, 20), _s(1, 30, 30), _s(2, 60, 60, 1)])
    assert export_page_f32(page)[1]["X-Pen-Runs"] == "0:2,1:1"
    assert [s["pen"] for s in export_page_json("ly", page)["strokes"]] == [0, 0, 1]
    assert export_page_f32(_page([]))[1]["X-Pen-Runs"] == ""


def test_layouts_stored_before_multi_colour_have_no_pens() -> None:
    assert layout_pens({}) == [] == layout_pens(LayoutConfig().model_dump(mode="json"))
    config = LayoutConfig(ink=InkConfig(enabled=True, pens=[InkPen(pen_id="a")])).model_dump(mode="json")
    assert layout_pens(config) == [{"index": 0, "pen_id": "a", "name": "笔 1", "color": "#1A1A1A"}]


def test_pen_change_detour_counts_as_travel() -> None:
    strokes = [_s(0, 100, 100), _s(1, 110, 100, 1)]
    two = optimize_page(_page(strokes), profile=PROFILE).stats
    one = optimize_page(_page([s.model_copy(update={"pen": 0}) for s in strokes]), profile=PROFILE).stats
    assert two.travel_mm > one.travel_mm + 200 and two.est_s > one.est_s


def test_vertical_text_keeps_its_reading_order_within_each_pen() -> None:
    config = _config(
        text=TextConfig(writing_direction="vertical"),
        ink=_ink(heading_pen="r"),
        optimize=OptimizeConfig(travel="greedy_2opt", join_tol_mm=0.0),
    )
    [page, *_] = compose_document(_doc(), None, config)
    assert {s.pen for s in page.strokes} == {0, 1}
    optimized = optimize_page(page, config.optimize, profile=PROFILE)
    assert _runs([s.pen for s in optimized.strokes]) == [0, 1]
    for pen in (0, 1):
        before, after = (
            [s.pts[:2] for s in p.strokes if s.pen == pen and not s.reversible] for p in (page, optimized)
        )
        assert after == [pytest.approx(xy, abs=0.01) for xy in before]
