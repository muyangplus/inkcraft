"""Thick and thin strokes: the pen height along a stroke, and the speed that goes with it."""

from __future__ import annotations

import math
import re

import pytest

from inkcraft.api.schemas import BrushConfig, ComposedPage, MachineProfile, OptimizeConfig, PenConfig, StrokeItem
from inkcraft.gcode.brush import active_brush, brush_limits, brush_path
from inkcraft.gcode.compiler import compile_page_gcode
from inkcraft.gcode.optimizer import optimize_page

BRUSH = BrushConfig(enabled=True, start_lift_mm=0.4, end_lift_mm=0.8, turn_press_mm=0.2, ramp_mm=2.0)


def _profile(up: float = 0.0, down: float = 4.5, brush: BrushConfig = BRUSH, **kw: object) -> MachineProfile:
    return MachineProfile(pen=PenConfig(mode="z", z_up_mm=up, z_down_mm=down, z_feed=2200, dwell_ms=0, brush=brush), **kw)


def _page(*strokes: StrokeItem) -> ComposedPage:
    return ComposedPage(page_index=0, width_mm=210, height_mm=297, strokes=list(strokes))


def _drawn(lines: list[str]) -> list[tuple[float, float, float, float]]:
    """(x, y, z, feed) after every drawing move."""
    pos = {"X": 0.0, "Y": 0.0, "Z": 0.0, "F": 0.0}
    out = []
    drawing = False
    for line in lines:
        words = {a: float(v) for a, v in re.findall(r"([XYZF])([-\d.]+)", line)}
        pos |= words
        drawing = line.startswith("G1") or (drawing and line[0] in "XYZ")
        if drawing:
            out.append((pos["X"], pos["Y"], pos["Z"], pos["F"]))
    return out


@pytest.mark.parametrize(("up", "down"), [(0.0, 4.5), (5.0, 0.0)])
def test_height_changes_at_both_ends_and_at_turns(up: float, down: float) -> None:
    towards_up = math.copysign(1.0, up - down)
    path = brush_path([(0, 0), (20, 0), (20, 20)], _profile(up, down), BRUSH)
    height = {(round(x, 3), round(y, 3)): (z - down) * towards_up for x, y, z in path}
    assert height == {
        (0, 0): pytest.approx(0.4), (2, 0): pytest.approx(0), (18, 0): pytest.approx(0),
        (20, 0): pytest.approx(-0.2), (20, 2): pytest.approx(0), (20, 18): pytest.approx(0),
        (20, 20): pytest.approx(0.8),
    }


def test_a_reversed_stroke_looks_the_same_on_paper() -> None:
    points = [(0.0, 0.0), (20.0, 0.0), (20.0, 20.0)]
    forward = brush_path(points, _profile(), BRUSH)
    backward = brush_path(points[::-1], _profile(), BRUSH, flipped=True)
    assert [tuple(round(v, 6) for v in p) for p in backward[::-1]] == [
        tuple(round(v, 6) for v in p) for p in forward
    ]


def test_dots_curves_and_short_strokes() -> None:
    assert {z for *_, z in brush_path([(0, 0), (0.5, 0.3)], _profile(), BRUSH)} == {4.5}
    circle = [(3 * math.cos(a / 10), 3 * math.sin(a / 10)) for a in range(60)]
    assert max(z for *_, z in brush_path(circle, _profile(), BRUSH)) == pytest.approx(4.5), "no turn in a curve"
    short = brush_path([(0, 0), (3, 0)], _profile(), BRUSH)
    assert [round(z, 3) for *_, z in short] == [4.1, 4.5, 4.5, 3.7], "a third for each taper"


def test_a_rounded_corner_counts_once() -> None:
    corner = [(0, 0), (9.8, 0), (9.95, 0.05), (10, 0.2), (10, 10)]
    deepest = [p for p in brush_path(corner, _profile(), BRUSH) if p[2] > 4.6]
    assert deepest and all(math.dist(p[:2], (10, 0)) < 1.2 for p in deepest)


def test_depths_are_limited_so_that_the_pen_still_counts_as_down() -> None:
    prof = _profile(up=0.0, down=2.0, brush=BrushConfig(enabled=True, start_lift_mm=5, end_lift_mm=5, turn_press_mm=1))
    limits = brush_limits(prof)
    brush = active_brush(prof)
    assert brush is not None
    assert (brush.start_lift_mm, brush.end_lift_mm, brush.turn_press_mm) == (0.8, 0.8, 0.2)
    assert (limits.lift_mm, limits.press_mm) == (0.8, 0.2)
    zs = [z for *_, z in brush_path([(0, 0), (10, 0), (10, 10)], prof, brush)]
    assert all(abs(z - 2.0) < abs(z - 0.0) for z in zs)


def test_only_handwriting_on_a_z_axis_is_affected() -> None:
    page = _page(
        StrokeItem(id=0, pts=[20, 20, 40, 20]),
        StrokeItem(id=1, pts=[20, 40, 40, 40], kind="table", reversible=True),
        StrokeItem(id=2, pts=[20, 60, 40, 60], kind="rule"),
    )
    levels = {y: set() for y in (20.0, 40.0, 60.0)}
    for _, y, z, _ in _drawn(compile_page_gcode(page, _profile()).lines):
        if y in levels:
            levels[y].add(z)
    assert len(levels[20.0]) > 1 and levels[40.0] == levels[60.0] == {4.5}

    off = _profile(brush=BRUSH.model_copy(update={"enabled": False}))
    plain = _profile(brush=BrushConfig())
    assert compile_page_gcode(page, off).lines == compile_page_gcode(page, plain).lines
    servo = MachineProfile(pen=PenConfig(brush=BRUSH))
    assert compile_page_gcode(page, servo).lines == compile_page_gcode(page, MachineProfile()).lines


def test_the_pen_height_never_changes_faster_than_z_feed() -> None:
    steep = BrushConfig(enabled=True, start_lift_mm=1.8, end_lift_mm=1.8, turn_press_mm=0.4, ramp_mm=0.5)
    page = _page(StrokeItem(id=0, pts=[20, 20, 60, 20, 60, 50]))
    fast = _profile(brush=steep, feed_draw=6000)
    compiled = compile_page_gcode(page, fast)
    moves = _drawn(compiled.lines)
    slowed = 0
    for (x0, y0, z0, _), (x1, y1, z1, f) in zip(moves, moves[1:]):
        dz = abs(z1 - z0)
        length = math.dist((x0, y0, z0), (x1, y1, z1))
        assert f * dz / length <= 2200 * 1.01
        slowed += f < 6000
    assert slowed >= 3 and moves[-2][3] == 6000, "back to full speed in between"
    assert compiled.est_s > compile_page_gcode(page, _profile(brush=BrushConfig(), feed_draw=6000)).est_s


def test_the_optimizer_says_which_strokes_it_turned_around() -> None:
    page = _page(StrokeItem(id=0, pts=[20, 20, 60, 20]), StrokeItem(id=1, pts=[20, 24, 60, 24]))
    order = optimize_page(page, OptimizeConfig(travel="min_time"), profile=_profile())
    for stroke in order.strokes:
        assert stroke.flipped == (stroke.pts[0] > stroke.pts[2])
    assert any(s.flipped for s in order.strokes)
    kept = optimize_page(page, OptimizeConfig(travel="greedy_2opt"), profile=_profile())
    assert not any(s.flipped for s in kept.strokes)
