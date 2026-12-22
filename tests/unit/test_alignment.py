"""Two-mark alignment: the solved profile must send the pen to where the sheet really lies."""

from __future__ import annotations

from itertools import product
import math
import random

import pytest

from inkcraft.api.schemas import ComposedPage, MachineProfile, StrokeItem, Vec2
from inkcraft.gcode.compiler import compile_page_gcode
from inkcraft.machine.alignment import (
    AlignmentError,
    AlignmentMark,
    PaperAlignment,
    solve_alignment,
)
from inkcraft.machine.geometry import page_to_machine

W, H = 210.0, 297.0
MARKS = ((30.0, 40.0), (180.0, 250.0))
ORIGINS = ("top_left", "top_right", "bottom_left", "bottom_right")


def _profile(**kw: object) -> MachineProfile:
    return MachineProfile.model_validate(
        {"origin": "top_left", "workspace_mm": {"x": 300, "y": 400}, "paper_change_pos_mm": {"x": 0, "y": 0}, **kw}
    )


def _on_sheet(profile: MachineProfile, dx: float, dy: float, turn: float, p: tuple[float, float]) -> tuple[float, float]:
    """Machine position of a printed point on a sheet lying shifted by (dx, dy) and turned.

    Worked out independently of offset_mm: move the point on the bed, then map it with a profile
    that has no shift or rotation of its own.
    """
    x = W - p[0] if profile.invert_x else p[0]
    y = H - p[1] if profile.invert_y else p[1]
    a = math.radians(turn)
    # Turned about the paper's top-left corner, as a hand would push it, then shifted.
    bx = x * math.cos(a) - y * math.sin(a) + dx
    by = x * math.sin(a) + y * math.cos(a) + dy
    bare = profile.model_copy(
        update={"offset_mm": Vec2(), "rotation_deg": 0.0, "invert_x": False, "invert_y": False}
    )
    return page_to_machine(bx, by, W, H, bare)


def _solve(profile: MachineProfile, dx: float, dy: float, turn: float) -> PaperAlignment:
    a, b = (AlignmentMark(p, _on_sheet(profile, dx, dy, turn, p)) for p in MARKS)
    return solve_alignment("a", profile, W, H, (a, b))


@pytest.mark.parametrize("origin", ORIGINS)
@pytest.mark.parametrize(("invert_x", "invert_y", "swap"), list(product((False, True), repeat=3)))
def test_every_point_lands_on_the_sheet(origin: str, invert_x: bool, invert_y: bool, swap: bool) -> None:
    rng = random.Random(7)
    for axes in ({}, {"x_axis": "left", "y_axis": "up"}):
        # The profile's own correction is replaced, not added to.
        profile = _profile(
            origin=origin, invert_x=invert_x, invert_y=invert_y, swap_xy=swap,
            offset_mm={"x": 4, "y": -6}, rotation_deg=1.0, **axes,
        )
        for dx, dy, turn in ((0, 0, 0), (7.3, -4.1, 0), (0, 0, 3), (-12, 9.5, -8)):
            aligned = _solve(profile, dx, dy, turn).applied_to(profile)
            assert aligned.rotation_deg == pytest.approx(turn, abs=1e-9)
            for _ in range(5):
                p = (rng.uniform(0, W), rng.uniform(0, H))
                assert page_to_machine(*p, W, H, aligned) == pytest.approx(
                    _on_sheet(profile, dx, dy, turn, p), abs=1e-6
                )


def test_the_compiled_pen_path_follows_the_sheet_but_parking_does_not() -> None:
    profile = _profile(pen={"mode": "servo"}, y_axis="up", offset_mm={"x": 1, "y": 1})
    alignment = _solve(profile, 5.0, 3.0, 2.0)
    points = [(40.0, 50.0), (90.0, 60.0)]
    page = ComposedPage(
        page_index=0, width_mm=W, height_mm=H,
        strokes=[StrokeItem(id=0, kind="text", pts=[c for p in points for c in p])],
    )
    compiled = compile_page_gcode(page, profile, alignment=alignment)
    want = [_on_sheet(profile, 5.0, 3.0, 2.0, p) for p in points]
    assert compiled.alignment_id == "a"
    assert compiled.stroke_start_xy[0] == pytest.approx(want[0], abs=0.002)
    end = next(line for line in compiled.lines if line.startswith("G1 X"))
    x, y = (float(w[1:]) for w in end.split()[1:3])
    assert (x, y) == pytest.approx(want[1], abs=0.002)
    plain = compile_page_gcode(page, profile)
    assert compiled.lines[-1] == plain.lines[-1] and plain.alignment_id is None


def test_length_error_is_shared_and_reported() -> None:
    profile = _profile()
    a, b = (30.0, 100.0), (130.0, 100.0)

    def solve(length: float) -> PaperAlignment:
        marks = (AlignmentMark(a, a), AlignmentMark(b, (30.0 + length, 100.0)))
        return solve_alignment("a", profile, W, H, marks)

    good = solve(100.4)
    assert not good.needs_size_calibration and good.residual_mm == pytest.approx(0.2)
    aligned = good.applied_to(profile)
    assert page_to_machine(*a, W, H, aligned) == pytest.approx((30.2, 100.0))
    assert page_to_machine(*b, W, H, aligned) == pytest.approx((130.2, 100.0))
    assert solve(101.0).needs_size_calibration and solve(98.0).needs_size_calibration
    with pytest.raises(AlignmentError, match="相差"):
        solve(106.0)


def test_unusable_marks_are_rejected() -> None:
    profile = _profile()
    with pytest.raises(AlignmentError, match="旋转"):
        _solve(profile, 0, 0, 15.5)
    assert _solve(profile, 0, 0, 14.5).turned_deg == pytest.approx(14.5)
    # A profile that writes upside down is still close to itself, also across ±180°.
    assert _solve(_profile(rotation_deg=178), 0, 0, -175).turned_deg == pytest.approx(7.0)
    a, b = (AlignmentMark(p, _on_sheet(profile, 0, 0, 0, p)) for p in MARKS)
    with pytest.raises(AlignmentError, match="旋转"):  # The two were swapped.
        solve_alignment("a", profile, W, H, (AlignmentMark(a.page, b.machine), AlignmentMark(b.page, a.machine)))
    with pytest.raises(AlignmentError, match="40"):
        near = (AlignmentMark((10, 10), (10, 10)), AlignmentMark((40, 30), (40, 30)))
        solve_alignment("a", profile, W, H, near)
    with pytest.raises(AlignmentError, match="纸面"):
        solve_alignment("a", profile, W, H, (a, AlignmentMark((250, 250), b.machine)))


def test_content_beyond_the_travel_and_other_paper_are_refused() -> None:
    profile = _profile(workspace_mm={"x": 210, "y": 297})

    def page(w: float, h: float) -> ComposedPage:
        return ComposedPage(
            page_index=0, width_mm=w, height_mm=h,
            strokes=[StrokeItem(id=0, kind="text", pts=[20, 100, 190, 100])],
        )

    compile_page_gcode(page(W, H), profile, alignment=_solve(profile, 15, 0, 0))
    with pytest.raises(AlignmentError, match="行程"):
        compile_page_gcode(page(W, H), profile, alignment=_solve(profile, 25, 0, 0))
    with pytest.raises(AlignmentError, match="行程"):
        compile_page_gcode(page(W, H), profile, alignment=_solve(profile, -25, 0, 0))
    with pytest.raises(AlignmentError, match="182×257"):
        compile_page_gcode(page(182, 257), profile, alignment=_solve(profile, 0, 0, 0))


def test_pen_change_position_does_not_follow_the_sheet() -> None:
    """A multi-colour page parks for the next pen where the machine profile says, however askew the sheet."""
    profile = _profile(pen_change_pos_mm={"x": 10, "y": 10})
    page = ComposedPage(
        page_index=0,
        width_mm=W,
        height_mm=H,
        strokes=[
            StrokeItem(id=0, pts=[50, 60, 80, 60], pen=0),
            StrokeItem(id=1, pts=[50, 90, 80, 90], pen=1),
        ],
    )
    plain = compile_page_gcode(page, profile)
    aligned = compile_page_gcode(page, profile, alignment=_solve(profile, 4.0, 3.0, 2.0))
    assert [len(c.pen_runs) for c in (plain, aligned)] == [len(plain.pen_runs)] * 2
    assert len(plain.pen_runs) >= 2
    end = plain.pen_runs[0].end_line
    assert aligned.lines[end - 1] == plain.lines[end - 1]
    assert aligned.stroke_start_xy[1] != plain.stroke_start_xy[1]
