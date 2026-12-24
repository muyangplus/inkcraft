"""G-code of the calibration drawings: measured lines, pen trials, nib scales and brush samples.

Both are placed next to the paper corner that is work zero, so the paper size need not be known.
"""

from __future__ import annotations

from dataclasses import dataclass
import math

from inkcraft.api.schemas import BrushConfig, MachineProfile
from inkcraft.gcode.brush import brush_path
from inkcraft.gcode.compiler import _fmt_coord, draw_feed, pen_down_commands, pen_up_commands
from inkcraft.machine.calibration import PenTrialPlan
from inkcraft.machine.geometry import machine_bounds, paper_offset_to_machine

Point = tuple[float, float]

# Distance from the paper corner to the drawing.
MARGIN_MM = 10.0
# The two lines start this far inside the drawing, so that their ticks do not touch.
_LINE_INSET_MM = 10.0
_TICK_MM = 6.0
MIN_LINE_MM = 50.0
_DEFAULT_LINE_MM = 200.0  # a common ruler length

_CELL_W_MM = 15.0
_CELL_H_MM = 10.0
_LABEL_MM = 7.0

# Nib offsets: one column per pen, a row to measure and a row to check.
_NIB_CELL_MM = 16.0
_NIB_SCALE_MM = 5  # the scale reaches this far each way, with a tick every millimetre
_NIB_CROSS_MM = 6.5  # sticks out beyond the scale

_BRUSH_CELL_W_MM = 11.0
_BRUSH_CELL_H_MM = 12.0


@dataclass(frozen=True)
class PatternStroke:
    points: list[Point]  # mm inside the drawing, y towards the paper bottom
    profile: MachineProfile  # pen pressure and speed of this stroke
    brush: BrushConfig | None = None


def line_limits(profile: MachineProfile, paper_w: float, paper_h: float) -> tuple[float, float]:
    """Longest horizontal and vertical line, in whole millimetres, that fits the paper and machine."""
    used = 2 * MARGIN_MM + _LINE_INSET_MM
    return (
        float(int(min(float(profile.workspace_mm.x), paper_w) - used)),
        float(int(min(float(profile.workspace_mm.y), paper_h) - used)),
    )


def default_line_mm(limit: float) -> float:
    return min(_DEFAULT_LINE_MM, float(int(limit // 10) * 10))


def compile_size_lines(profile: MachineProfile, horizontal_mm: float, vertical_mm: float) -> list[str]:
    """One line along each machine axis, with a tick at either end to measure between."""
    inset, half = _LINE_INSET_MM, _TICK_MM / 2.0
    y = x = half
    strokes = [
        [(inset, y - half), (inset, y + half)],
        [(inset, y), (inset + horizontal_mm, y)],
        [(inset + horizontal_mm, y - half), (inset + horizontal_mm, y + half)],
        [(x - half, inset), (x + half, inset)],
        [(x, inset), (x, inset + vertical_mm)],
        [(x - half, inset + vertical_mm), (x + half, inset + vertical_mm)],
    ]
    return _compile(
        [PatternStroke(pts, profile) for pts in strokes],
        profile,
        inset + horizontal_mm,
        inset + vertical_mm,
        mirror=False,
    )


# Labels inside a 1 x 1 box, scaled when drawn.
_GLYPHS: dict[str, list[list[Point]]] = {
    "1": [[(0.2, 0.25), (0.5, 0), (0.5, 1)]],
    "2": [[(0, 0.2), (0.3, 0), (0.8, 0.1), (0.8, 0.4), (0, 1), (0.9, 1)]],
    "3": [[(0, 0), (0.8, 0), (0.4, 0.4), (0.8, 0.65), (0.6, 1), (0, 0.95)]],
    "4": [[(0.6, 1), (0.6, 0), (0, 0.7), (0.9, 0.7)]],
    "5": [[(0.8, 0), (0.1, 0), (0.1, 0.45), (0.7, 0.45), (0.8, 0.75), (0.5, 1), (0, 0.95)]],
    "6": [[(0.7, 0), (0.1, 0.55), (0.15, 0.95), (0.7, 0.95), (0.75, 0.6), (0.1, 0.6)]],
    "A": [[(0, 1), (0.45, 0), (0.9, 1)], [(0.2, 0.6), (0.7, 0.6)]],
    "B": [[(0, 0), (0, 1), (0.7, 0.95), (0.8, 0.7), (0.6, 0.5), (0, 0.5)], [(0, 0), (0.6, 0.05), (0.7, 0.3), (0.6, 0.5)]],
    "C": [[(0.85, 0.15), (0.5, 0), (0.1, 0.25), (0.1, 0.75), (0.5, 1), (0.85, 0.85)]],
    "D": [[(0, 0), (0, 1), (0.5, 1), (0.85, 0.7), (0.85, 0.3), (0.5, 0), (0, 0)]],
}


def _label(text: str, x: float, y: float) -> list[list[Point]]:
    w, h = 2.6, 4.0
    return [[(x + px * w, y + py * h) for px, py in stroke] for stroke in _GLYPHS[text]]


def _sample(x: float, y: float) -> list[list[Point]]:
    """Short strokes that show skipped ink (long line, late start) and shaking (zigzag)."""
    return [
        [(x, y + 1.0), (x + 11.0, y + 1.0)],
        [(x + i * 1.0, y + (6.5 if i % 2 == 0 else 3.0)) for i in range(9)],
        [(x + 9.5, y + 3.0), (x + 9.5, y + 6.5)],
        [(x + 11.0, y + 3.0), (x + 11.0, y + 4.5)],
    ]


def pen_trial_size(plan: PenTrialPlan) -> tuple[float, float]:
    return (
        _LABEL_MM + _CELL_W_MM * len(plan.feeds),
        _LABEL_MM + _CELL_H_MM * len(plan.levels),
    )


def compile_pen_trial(profile: MachineProfile, plan: PenTrialPlan) -> list[str]:
    """Rows 1.. are pen pressures (lightest first), columns A.. are speeds (slowest first).

    Pressure never decreases while drawing, so the operator can stop before it gets too much. The
    labels of lighter rows would be illegible, so they wait until the current pressure is reached.
    """
    now = profile.model_copy(update={"pen": plan.levels[plan.current_level].pen})
    strokes: list[PatternStroke] = []

    def add(paths: list[list[Point]], variant: MachineProfile) -> None:
        strokes.extend(PatternStroke(p, variant) for p in paths)

    def row_y(row: int) -> float:
        return _LABEL_MM + row * _CELL_H_MM

    for row, level in enumerate(plan.levels):
        variant = profile.model_copy(update={"pen": level.pen})
        if row == plan.current_level:
            for col in range(len(plan.feeds)):
                add(_label("ABCD"[col], _LABEL_MM + col * _CELL_W_MM + 4.0, 0.0), now)
            for earlier in range(row):
                add(_label(str(earlier + 1), 0.0, row_y(earlier) + 1.5), now)
        if row >= plan.current_level:
            add(_label(str(row + 1), 0.0, row_y(row) + 1.5), variant)
        for col, feed in enumerate(plan.feeds):
            cell = variant.model_copy(update={"feed_draw": feed})
            add(_sample(_LABEL_MM + col * _CELL_W_MM, row_y(row)), cell)

    width, height = pen_trial_size(plan)
    return _compile(strokes, profile, width, height, mirror=True)


def _nib_centre(column: int, row: int) -> Point:
    return ((column + 0.5) * _NIB_CELL_MM, (row + 0.5) * _NIB_CELL_MM)


def _cross(centre: Point, reach: float) -> list[list[Point]]:
    x, y = centre
    return [[(x - reach, y), (x + reach, y)], [(x, y - reach), (x, y + reach)]]


def compile_nib_scales(profile: MachineProfile, pen_count: int) -> list[str]:
    """Millimetre scales for every pen but the first, which draws them. Columns are numbered from 2."""
    paths: list[list[Point]] = []
    for column in range(pen_count - 1):
        for row in range(2):
            x, y = centre = _nib_centre(column, row)
            paths += _cross(centre, _NIB_SCALE_MM)
            for mm in range(1, _NIB_SCALE_MM + 1):
                half = 1.0 if mm == _NIB_SCALE_MM else 0.5
                for d in (-mm, mm):
                    paths.append([(x + d, y - half), (x + d, y + half)])
                    paths.append([(x - half, y + d), (x + half, y + d)])
            paths += _label(str(column + 2), x + 2.6, y - 6.2)
    return _compile_nib([PatternStroke(p, profile) for p in paths], profile, pen_count, (0.0, 0.0))


def compile_nib_cross(
    profile: MachineProfile, pen_count: int, column: int, shift: Point | None
) -> list[str]:
    """The cross of the pen in ``column`` (0 = second pen). ``shift``: its compensation, to check it."""
    strokes = [
        PatternStroke(p, profile)
        for p in _cross(_nib_centre(column, 0 if shift is None else 1), _NIB_CROSS_MM)
    ]
    return _compile_nib(strokes, profile, pen_count, shift or (0.0, 0.0))


def _compile_nib(
    strokes: list[PatternStroke], profile: MachineProfile, pen_count: int, shift: Point
) -> list[str]:
    width, height = (pen_count - 1) * _NIB_CELL_MM, 2 * _NIB_CELL_MM
    return _compile(strokes, profile, width, height, mirror=True, shift=shift)


def _brush_samples(x: float, y: float) -> list[list[Point]]:
    """Horizontal, vertical, a turn, a falling stroke to the left and one to the right."""

    def cell(i: int) -> float:
        return x + i * _BRUSH_CELL_W_MM

    return [
        [(cell(0), y + 4.0), (cell(0) + 8.0, y + 3.6)],
        [(cell(1) + 4.0, y), (cell(1) + 4.0, y + 8.0)],
        [(cell(2), y + 1.0), (cell(2) + 7.0, y + 0.6), (cell(2) + 6.0, y + 8.0)],
        [(cell(3) + 7.0, y), (cell(3) + 5.8, y + 3.2), (cell(3) + 3.6, y + 6.0), (cell(3), y + 8.0)],
        [(cell(4), y), (cell(4) + 1.8, y + 3.4), (cell(4) + 4.4, y + 6.2), (cell(4) + 8.0, y + 8.0)],
    ]


def compile_brush_trial(profile: MachineProfile, levels: list[BrushConfig]) -> list[str]:
    """One numbered row of basic strokes per level."""
    strokes: list[PatternStroke] = []
    for row, brush in enumerate(levels):
        y = row * _BRUSH_CELL_H_MM
        strokes += [PatternStroke(p, profile) for p in _label(str(row + 1), 0.0, y + 2.0)]
        strokes += [PatternStroke(p, profile, brush) for p in _brush_samples(_LABEL_MM, y)]
    width = _LABEL_MM + 5 * _BRUSH_CELL_W_MM
    return _compile(strokes, profile, width, len(levels) * _BRUSH_CELL_H_MM, mirror=True)


def _compile(
    strokes: list[PatternStroke],
    profile: MachineProfile,
    width: float,
    height: float,
    *,
    mirror: bool,
    shift: Point = (0.0, 0.0),
) -> list[str]:
    """``mirror`` applies the profile's mirrors, so that labels come out the way normal text does.

    ``shift`` is added to the machine coordinates.
    """
    left = -(MARGIN_MM + width) if profile.origin.endswith("_right") else MARGIN_MM
    top = -(MARGIN_MM + height) if profile.origin.startswith("bottom") else MARGIN_MM
    x0, y0, x1, y1 = machine_bounds(profile)

    def place(point: Point) -> Point:
        x, y = point
        if mirror and profile.invert_x:
            x = width - x
        if mirror and profile.invert_y:
            y = height - y
        mx, my = paper_offset_to_machine(profile, left + x, top + y)
        mx, my = mx + shift[0], my + shift[1]
        if not (x0 - 0.01 <= mx <= x1 + 0.01 and y0 - 0.01 <= my <= y1 + 0.01):
            raise ValueError(
                f"校准图案（{width:g}×{height:g} mm，距纸边 {MARGIN_MM:g} mm）放不进写字机幅面 "
                f"{profile.workspace_mm.x:g}×{profile.workspace_mm.y:g} mm"
            )
        return mx, my

    def words(point: Point) -> str:
        return f"X{_fmt_coord(point[0])} Y{_fmt_coord(point[1])}"

    travel = f"F{int(round(max(100.0, profile.feed_travel)))}"
    lines = ["G21", "G90", "G17", "G94", *pen_up_commands(profile)]
    for stroke in strokes:
        feed = f"F{int(round(max(100.0, stroke.profile.feed_draw)))}"
        points = [place(p) for p in stroke.points]
        lines.append(f"G0 {words(points[0])} {travel}")
        if stroke.brush is None:
            lines += pen_down_commands(stroke.profile)
            lines += [f"G1 {words(p)} {feed}" for p in points[1:]]
        else:
            path = brush_path(points, stroke.profile, stroke.brush)
            lines += pen_down_commands(stroke.profile, z_mm=path[0][2])
            for (ax, ay, az), (bx, by, bz) in zip(path, path[1:]):
                speed = draw_feed(stroke.profile, math.dist((ax, ay), (bx, by)), bz - az)
                lines.append(f"G1 {words((bx, by))} Z{_fmt_coord(bz)} F{speed}")
        lines += pen_up_commands(stroke.profile)
    lines.append(f"G0 X0 Y0 {travel}")
    return lines
