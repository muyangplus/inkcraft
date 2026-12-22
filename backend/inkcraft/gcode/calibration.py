"""G-code of the calibration drawings: two measured lines and the pen trial grid.

Both are placed next to the paper corner that is work zero, so the paper size need not be known.
"""

from __future__ import annotations

from dataclasses import dataclass

from inkcraft.api.schemas import MachineProfile
from inkcraft.gcode.compiler import _fmt_coord, pen_down_commands, pen_up_commands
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


@dataclass(frozen=True)
class PatternStroke:
    points: list[Point]  # mm inside the drawing, y towards the paper bottom
    profile: MachineProfile  # pen pressure and speed of this stroke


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


def _compile(
    strokes: list[PatternStroke], profile: MachineProfile, width: float, height: float, *, mirror: bool
) -> list[str]:
    """``mirror`` applies the profile's mirrors, so that labels come out the way normal text does."""
    left = -(MARGIN_MM + width) if profile.origin.endswith("_right") else MARGIN_MM
    top = -(MARGIN_MM + height) if profile.origin.startswith("bottom") else MARGIN_MM
    x0, y0, x1, y1 = machine_bounds(profile)

    def place(point: Point) -> str:
        x, y = point
        if mirror and profile.invert_x:
            x = width - x
        if mirror and profile.invert_y:
            y = height - y
        mx, my = paper_offset_to_machine(profile, left + x, top + y)
        if not (x0 - 0.01 <= mx <= x1 + 0.01 and y0 - 0.01 <= my <= y1 + 0.01):
            raise ValueError(
                f"校准图案（{width:g}×{height:g} mm，距纸边 {MARGIN_MM:g} mm）放不进写字机幅面 "
                f"{profile.workspace_mm.x:g}×{profile.workspace_mm.y:g} mm"
            )
        return f"X{_fmt_coord(mx)} Y{_fmt_coord(my)}"

    travel = f"F{int(round(max(100.0, profile.feed_travel)))}"
    lines = ["G21", "G90", "G17", "G94", *pen_up_commands(profile)]
    for stroke in strokes:
        feed = f"F{int(round(max(100.0, stroke.profile.feed_draw)))}"
        lines.append(f"G0 {place(stroke.points[0])} {travel}")
        lines += pen_down_commands(stroke.profile)
        lines += [f"G1 {place(p)} {feed}" for p in stroke.points[1:]]
        lines += pen_up_commands(stroke.profile)
    lines.append(f"G0 X0 Y0 {travel}")
    return lines
