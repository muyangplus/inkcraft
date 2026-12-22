"""Locate the stroke to resume from after a feed hold.

GRBL answers ``ok`` once a line is *queued* in its planner, not once it is executed. The
soft reset used to lift the pen on pause discards that queue, so resuming from the last
acknowledged line would silently skip every stroke still waiting in it. The pen position
at standstill tells which queued line was really being executed.
"""

from __future__ import annotations

import math
import re

from inkcraft.gcode.compiler import CompiledGcode

_XY_RE = re.compile(r"([XY])([-+]?\d*\.?\d+)")
_MOTION_RE = re.compile(r"^(?:G0?[01](?!\d)|[XYZ])")

# Step quantisation (1/80 mm) plus the 3-decimal rounding of status reports.
_MATCH_TOL_MM = 0.03
# Further away than this, the position is unrelated to the queued path (e.g. custom G-code).
_MAX_OFF_PATH_MM = 0.5

_Point = tuple[float, float]


def locate_resume_point(
    compiled: CompiledGcode,
    acked_line: int,
    wpos_xy: _Point,
    *,
    start_line: int,
    planner_blocks: int,
) -> tuple[int, int]:
    """Return ``(stroke_index, line_index)`` of the first stroke not fully drawn.

    ``start_line`` is where the interrupted stream began. When the position is ambiguous
    the earlier stroke wins: inking a stroke twice is recoverable, a missing one is not.
    """
    first = _stroke_at(compiled, start_line)
    if acked_line < start_line:
        return first, _stroke_line(compiled, first)

    # Oldest line that may still have been executing: a full planner plus the active block.
    remaining = max(1, planner_blocks) + 2
    oldest = acked_line
    while oldest > start_line and remaining > 0:
        if _MOTION_RE.match(compiled.lines[oldest]):
            remaining -= 1
        oldest -= 1
    lo = max(first, _stroke_at(compiled, oldest))

    segments = _path_segments(compiled, lo, acked_line, is_stream_start=lo == first)
    if not segments:
        return lo, _stroke_line(compiled, lo)

    dists = [_segment_distance(wpos_xy, a, b) for _, a, b in segments]
    best = min(dists)
    if best > _MAX_OFF_PATH_MM:
        return lo, _stroke_line(compiled, lo)
    hit = next(i for i, d in enumerate(dists) if d <= best + _MATCH_TOL_MM)

    stroke, _, seg_end = segments[hit]
    # Standing where the travel to a stroke ends, its pen-down may still be pending. That matters for
    # dots, which are too short to tell their start from their end.
    only_travelled = hit == 0 or segments[hit - 1][0] != stroke
    left_mm = math.dist(wpos_xy, seg_end) + sum(
        math.dist(a, b) for s, a, b in segments[hit + 1 :] if s == stroke
    )
    # Only a stroke whose drawing moves were all queued can be finished.
    fully_queued = acked_line + 1 >= len(compiled.lines) or _stroke_at(compiled, acked_line + 1) > stroke
    finished = not only_travelled and left_mm <= best + 2 * _MATCH_TOL_MM
    if finished and fully_queued and stroke < len(compiled.stroke_to_line):
        stroke += 1
    return stroke, _stroke_line(compiled, stroke)


def _stroke_at(compiled: CompiledGcode, line: int) -> int:
    """Stroke owning ``line``; preamble maps to 0 and epilogue to the stroke count."""
    total = len(compiled.stroke_to_line)
    if line >= len(compiled.line_to_stroke):
        return total
    stroke = compiled.line_to_stroke[max(0, line)]
    if stroke >= 0:
        return stroke
    return 0 if total and line < compiled.stroke_to_line[0] else total


def _stroke_line(compiled: CompiledGcode, stroke: int) -> int:
    line = compiled.stroke_to_line.get(stroke)
    if line is not None:
        return line
    # Past the last stroke: first epilogue line.
    line = len(compiled.lines)
    while line > 0 and compiled.line_to_stroke[line - 1] < 0:
        line -= 1
    return line


def _path_segments(
    compiled: CompiledGcode, lo: int, acked_line: int, *, is_stream_start: bool
) -> list[tuple[int, _Point, _Point]]:
    """XY segments (travel included) from stroke ``lo`` up to ``acked_line``."""
    pos: _Point | None = None
    walk_from = lo
    if not is_stream_start:
        walk_from = lo - 1  # walked only to learn where the travel into ``lo`` begins
    elif lo == 0:
        pos = (0.0, 0.0)

    segments: list[tuple[int, _Point, _Point]] = []
    for idx in range(_stroke_line(compiled, walk_from), acked_line + 1):
        line = compiled.lines[idx]
        if not _MOTION_RE.match(line):
            continue
        words = {axis: float(val) for axis, val in _XY_RE.findall(line)}
        if not words:
            continue
        if pos is None and len(words) < 2:
            pos = compiled.stroke_start_xy.get(_stroke_at(compiled, idx))
            if pos is None:
                continue
        target = (words.get("X", pos[0] if pos else 0.0), words.get("Y", pos[1] if pos else 0.0))
        stroke = _stroke_at(compiled, idx)
        if stroke >= lo:
            segments.append((stroke, pos or target, target))
        pos = target
    return segments


def _segment_distance(p: _Point, a: _Point, b: _Point) -> float:
    dx, dy = b[0] - a[0], b[1] - a[1]
    len_sq = dx * dx + dy * dy
    if len_sq <= 1e-12:
        return math.dist(p, a)
    t = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / len_sq))
    return math.dist(p, (a[0] + t * dx, a[1] + t * dy))
