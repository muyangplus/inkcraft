"""Size lines, step correction and the pen trial grid, checked on the G-code the machine receives."""

from __future__ import annotations

import itertools
import re

import pytest

from inkcraft.api.schemas import MachineProfile, PenConfig, Vec2
from inkcraft.gcode.calibration import (
    compile_pen_trial,
    compile_size_lines,
    default_line_mm,
    line_limits,
)
from inkcraft.grbl.controller_calibration import zero_effect
from inkcraft.machine.calibration import correct_steps, plan_pen_trial, step_key
from inkcraft.machine.geometry import machine_bounds

ORIGINS = ["top_left", "top_right", "bottom_left", "bottom_right"]
Z_PEN = PenConfig(mode="z", dwell_ms=0, z_up_mm=0.0, z_down_mm=4.5)
LIFT_UP = PenConfig(mode="z", dwell_ms=0, z_up_mm=5.0, z_down_mm=0.0)


def pen_down_paths(lines: list[str]) -> list[tuple[str, str, list[tuple[float, float]]]]:
    """``(pen command, feed, machine XY points)`` of every stroke with the pen on the paper."""
    x = y = 0.0
    pen: str | None = None
    out: list[tuple[str, str, list[tuple[float, float]]]] = []
    for line in lines:
        if line.startswith("G1 Z") or line.startswith("M3"):
            pen = line
            out.append((line, "", [(x, y)]))
        elif line.startswith("G0 Z") or line == "M5":
            pen = None
        elif "X" in line:
            x, y = (float(re.search(rf"{a}(-?[\d.]+)", line).group(1)) for a in "XY")  # type: ignore[union-attr]
            if line.startswith("G1"):
                assert pen is not None
                cmd, _, pts = out[-1]
                out[-1] = (cmd, line.split("F")[1], [*pts, (x, y)])
            else:
                assert pen is None, "travelled with the pen down"
    assert pen is None
    return out


@pytest.mark.parametrize("swap", [False, True])
def test_new_steps_follow_the_measured_length(swap: bool) -> None:
    prof = MachineProfile(swap_xy=swap)
    settings = {100: 250.0, 101: 80.0}
    h = correct_steps(prof, "horizontal", 200.0, 190.0, settings)
    v = correct_steps(prof, "vertical", 200.0, 210.0, settings)
    assert (h.key, v.key) == ((101, 100) if swap else (100, 101))
    assert h.new_steps == pytest.approx(settings[h.key] * 200 / 190, abs=1e-3)
    assert v.new_steps == pytest.approx(settings[v.key] * 200 / 210, abs=1e-3)
    # What the machine really moves per step is unchanged, so the line now comes out right.
    assert 190.0 / settings[h.key] * h.new_steps == pytest.approx(200.0, abs=0.01)


def test_implausible_or_negligible_measurements_change_nothing() -> None:
    prof = MachineProfile()
    settings = {100: 250.0, 101: 250.0}
    for measured in (159.0, 241.0, 20.0, 0.0, float("nan")):
        with pytest.raises(ValueError):
            correct_steps(prof, "horizontal", 200.0, measured, settings)
    same = correct_steps(prof, "horizontal", 200.0, 200.2, settings)
    assert (same.needed, same.new_steps) == (False, 250.0)
    for missing in ({}, {100: 0.0}):
        with pytest.raises(ValueError, match="固件步数"):
            correct_steps(prof, "horizontal", 200.0, 199.0, missing)


@pytest.mark.parametrize(
    ("origin", "x_axis", "y_axis", "swap"),
    [*itertools.product(ORIGINS, ["auto"], ["auto"], [False, True]), ("top_left", "right", "up", False)],
)
def test_size_lines_run_along_one_machine_axis(origin: str, x_axis: str, y_axis: str, swap: bool) -> None:
    prof = MachineProfile.model_validate(
        {
            "origin": origin, "x_axis": x_axis, "y_axis": y_axis, "swap_xy": swap, "invert_x": True,
            "offset_mm": {"x": 7, "y": -3}, "rotation_deg": 5.0,
        }
    )
    paths = [pts for _, _, pts in pen_down_paths(compile_size_lines(prof, 180.0, 200.0))]
    assert len(paths) == 6
    x0, y0, x1, y1 = machine_bounds(prof)
    assert all(x0 <= x <= x1 and y0 <= y <= y1 for pts in paths for x, y in pts)

    def span(pts: list[tuple[float, float]]) -> tuple[float, float]:
        return abs(pts[-1][0] - pts[0][0]), abs(pts[-1][1] - pts[0][1])

    for direction, line, length in (("horizontal", paths[1], 180.0), ("vertical", paths[4], 200.0)):
        along_y = step_key(prof, direction) == 101  # type: ignore[arg-type]
        assert span(line) == pytest.approx((0.0, length) if along_y else (length, 0.0), abs=1e-6)


def test_line_lengths_respect_paper_and_workspace() -> None:
    prof = MachineProfile(workspace_mm=Vec2(x=150, y=400))
    assert line_limits(prof, 210, 297) == (120.0, 267.0)
    assert (default_line_mm(127.0), default_line_mm(267.0)) == (120.0, 200.0)
    with pytest.raises(ValueError, match="放不进"):
        compile_size_lines(prof, 180.0, 100.0)


@pytest.mark.parametrize("pen", [Z_PEN, LIFT_UP], ids=["down-is-plus", "down-is-minus"])
def test_z_levels_get_heavier_and_never_reach_the_lifted_height(pen: PenConfig) -> None:
    prof = MachineProfile(pen=pen, feed_draw=2600, feed_travel=6000)
    for step in (None, 0.05, 99.0):
        plan = plan_pen_trial(prof, {}, step)
        depth = [abs(lv.value - pen.z_up_mm) for lv in plan.levels]
        travel = abs(pen.z_down_mm - pen.z_up_mm)
        assert depth == sorted(depth) and len(set(depth)) == 5
        assert min(depth) > travel / 2 and max(depth) <= travel + 1.0
        assert plan.levels[plan.current_level].value == pen.z_down_mm
        assert plan.feeds[plan.current_feed] == 2600
        assert max(plan.feeds) <= 6000 and min(plan.feeds) >= 100
    with pytest.raises(ValueError, match="抬笔"):
        plan_pen_trial(MachineProfile(pen=pen.model_copy(update={"z_down_mm": pen.z_up_mm})), {})


def test_speeds_stay_below_the_firmware_limit() -> None:
    prof = MachineProfile(feed_draw=2400, feed_travel=5000)
    assert max(plan_pen_trial(prof, {110: 2500.0, 111: 9000.0}).feeds) == 2400


def test_servo_levels_change_only_the_s_value() -> None:
    up_is_high = PenConfig(servo_up="M3 S120", servo_down="M3 S40 P1")
    plan = plan_pen_trial(MachineProfile(pen=up_is_high), {30: 1000.0})
    assert [lv.pen.servo_down for lv in plan.levels][plan.current_level] == "M3 S40 P1"
    values = [lv.value for lv in plan.levels]
    assert values == sorted(values, reverse=True) and max(values) < 120 and min(values) > 0
    assert all(re.fullmatch(r"M3 S\d+ P1", lv.pen.servo_down) for lv in plan.levels)
    capped = plan_pen_trial(MachineProfile(pen=PenConfig(servo_down="M3 S995")), {30: 1000.0}, 50.0)
    assert max(lv.value for lv in capped.levels) == 995

    no_s = plan_pen_trial(MachineProfile(pen=PenConfig(servo_down="M4")), {})
    assert len(no_s.levels) == 1 and len(no_s.feeds) > 1 and no_s.note and "S 值" in no_s.note


def test_laser_levels_stay_in_range() -> None:
    plan = plan_pen_trial(MachineProfile(pen=PenConfig(mode="laser", laser_power=1000)), {30: 1000.0})
    assert [lv.pen.laser_power for lv in plan.levels] == [800, 900, 1000]
    assert [lv.pen.laser_power for lv in plan_pen_trial(
        MachineProfile(pen=PenConfig(mode="laser", laser_power=2)), {}).levels] == [1, 2, 3, 4]
    with pytest.raises(ValueError):
        plan_pen_trial(MachineProfile(pen=PenConfig(mode="laser", laser_power=0)), {})


@pytest.mark.parametrize("origin", ORIGINS)
@pytest.mark.parametrize("mirror", [False, True])
def test_grid_is_drawn_lightest_first_and_upright(origin: str, mirror: bool) -> None:
    prof = MachineProfile.model_validate(
        {"origin": origin, "invert_x": mirror, "pen": Z_PEN.model_dump(), "feed_draw": 2600, "feed_travel": 6000}
    )
    plan = plan_pen_trial(prof, {})
    paths = pen_down_paths(compile_pen_trial(prof, plan))
    depth = [float(re.search(r"Z([\d.]+)", cmd).group(1)) for cmd, _, _ in paths]  # type: ignore[union-attr]
    assert depth == sorted(depth), "pressure must never decrease"
    assert set(depth) == {lv.value for lv in plan.levels}
    # The long line of every cell: rows go down the paper, columns to the right (as normal text does).
    cells = [
        (d, float(feed), pts[0]) for d, (_, feed, pts) in zip(depth, paths)
        if len(pts) == 2 and abs(pts[1][0] - pts[0][0]) > 10.5
    ]
    assert len(cells) == len(plan.levels) * len(plan.feeds)
    down = -1.0 if origin.startswith("bottom") else 1.0
    right = (-1.0 if origin.endswith("_right") else 1.0) * (-1.0 if mirror else 1.0)
    for (d1, f1, p1), (d2, f2, p2) in itertools.combinations(cells, 2):
        assert (d2 > d1) == ((p2[1] - p1[1]) * down > 1), "deeper rows are further down"
        if d1 == d2:
            assert f2 > f1 and (p2[0] - p1[0]) * right > 1, "faster columns are further right"


@pytest.mark.parametrize(
    ("command", "effect"),
    [
        ("G92 X0 Y0", "set"), ("g92x0y0", "set"), ("G92 X5", "unknown"), ("G92 Z0", None),
        ("G92.1", "unknown"), ("G10 L20 P1 X0 Y0", "unknown"), ("G55", "unknown"), ("$H", "unknown"),
        ("$RST=#", "unknown"), ("G0 X10 Y10", None), ("G1 X92 Y54", None), ("M3 S90", None),
        ("$J=G91 X10 F500", None), ("$$", None), ("G4 P0.1", None),
    ],
)
def test_commands_that_change_the_work_zero(command: str, effect: str | None) -> None:
    assert zero_effect(command) == effect
