"""Pen height along a stroke: a soft nib draws thinner where it is lifted and wider where pressed.

Only a stepper Z axis can do this. Heights stay nearer to "down" than to "up" throughout, because
pen state tracking, and with it the lift on an E-Stop, tells the two apart by distance.
"""

from __future__ import annotations

from dataclasses import dataclass
import math

from inkcraft.api.schemas import BrushConfig, MachineProfile

Point = tuple[float, float]
Point3 = tuple[float, float, float]

_MAX_LIFT_SHARE = 0.4  # of the travel between "up" and "down"
_MAX_PRESS_SHARE = 0.1
_MAX_PRESS_MM = 0.5
# Dots are too short to taper; they would only turn out faint.
_MIN_LENGTH_MM = 1.0
_CORNER_DEG = 50.0
# Direction is compared this far before and after a point: hand jitter rounds off corners.
_CORNER_REACH_MM = 0.6


@dataclass(frozen=True, slots=True)
class BrushLimits:
    lift_mm: float
    press_mm: float


def brush_limits(profile: MachineProfile) -> BrushLimits:
    travel = abs(profile.pen.z_down_mm - profile.pen.z_up_mm)
    return BrushLimits(
        round(travel * _MAX_LIFT_SHARE, 3), round(min(_MAX_PRESS_MM, travel * _MAX_PRESS_SHARE), 3)
    )


def limited_brush(profile: MachineProfile, brush: BrushConfig, strength: float = 1.0) -> BrushConfig:
    """``brush`` with its depths multiplied by ``strength`` and kept within what the pen travel allows."""
    limits = brush_limits(profile)
    return brush.model_copy(
        update={
            "start_lift_mm": round(min(limits.lift_mm, brush.start_lift_mm * strength), 3),
            "end_lift_mm": round(min(limits.lift_mm, brush.end_lift_mm * strength), 3),
            "turn_press_mm": round(min(limits.press_mm, brush.turn_press_mm * strength), 3),
        }
    )


def active_brush(profile: MachineProfile) -> BrushConfig | None:
    """The brush settings to write with, or None when every stroke keeps one height."""
    pen = profile.pen
    if pen.mode != "z" or not pen.brush.enabled:
        return None
    brush = limited_brush(profile, pen.brush)
    return brush if brush.start_lift_mm or brush.end_lift_mm or brush.turn_press_mm else None


def brush_path(
    points: list[Point], profile: MachineProfile, brush: BrushConfig, *, flipped: bool = False
) -> list[Point3]:
    """``points`` with a Z height each, plus the points where the height starts or stops changing.

    ``flipped``: the stroke is drawn from its end to its start, so the two tapers swap places.
    """
    z_down = float(profile.pen.z_down_mm)
    up = 1.0 if profile.pen.z_up_mm >= z_down else -1.0
    pts = [p for i, p in enumerate(points) if i == 0 or math.dist(p, points[i - 1]) >= 1e-5]
    at = [0.0]
    for a, b in zip(pts, pts[1:]):
        at.append(at[-1] + math.dist(a, b))
    length = at[-1]
    if length < _MIN_LENGTH_MM:
        return [(x, y, z_down) for x, y in pts]

    ramp = min(brush.ramp_mm, length / 3.0)
    head, tail = brush.start_lift_mm, brush.end_lift_mm
    if flipped:
        head, tail = tail, head
    corners = _corners(pts, at, ramp) if brush.turn_press_mm > 0 else []

    def height(s: float) -> float:
        lift = max(head * (1.0 - s / ramp), tail * (1.0 - (length - s) / ramp), 0.0)
        press = max((1.0 - abs(s - c) / ramp for c in corners), default=0.0)
        return z_down + up * (lift - brush.turn_press_mm * max(0.0, press))

    # The height is linear between these, so that no other points are needed.
    knots = {ramp, length - ramp}
    for c in corners:
        knots |= {c - ramp, c + ramp}
    knots |= {(a + b) / 2.0 for a, b in zip(corners, corners[1:]) if b - a < 2.0 * ramp}

    out: list[Point3] = []
    pending = sorted(k for k in knots if 0.0 < k < length)
    for i, (point, s) in enumerate(zip(pts, at)):
        while pending and pending[0] < s:
            k = pending.pop(0)
            if k - at[i - 1] > 0.01 and s - k > 0.01:  # else the vertex itself is close enough
                x, y = _along(pts, at, k)
                out.append((x, y, height(k)))
        out.append((*point, height(s)))
    return out


def _along(pts: list[Point], at: list[float], s: float) -> Point:
    """The point ``s`` mm along the polyline."""
    if s <= 0.0:
        return pts[0]
    for i in range(1, len(pts)):
        if s <= at[i]:
            t = (s - at[i - 1]) / (at[i] - at[i - 1])
            (x0, y0), (x1, y1) = pts[i - 1], pts[i]
            return (x0 + (x1 - x0) * t, y0 + (y1 - y0) * t)
    return pts[-1]


def _corners(pts: list[Point], at: list[float], spacing: float) -> list[float]:
    """Positions of sharp turns, at least ``spacing`` apart; the sharpest win."""
    found: list[tuple[float, float]] = []
    for i in range(1, len(pts) - 1):
        x, y = pts[i]
        ax, ay = _along(pts, at, at[i] - _CORNER_REACH_MM)
        bx, by = _along(pts, at, at[i] + _CORNER_REACH_MM)
        turn = math.atan2(by - y, bx - x) - math.atan2(y - ay, x - ax)
        degrees = abs(math.degrees(math.remainder(turn, math.tau)))
        if degrees >= _CORNER_DEG:
            found.append((degrees, at[i]))
    kept: list[float] = []
    for _, s in sorted(found, key=lambda f: (-f[0], f[1])):
        if all(abs(s - k) >= spacing for k in kept):
            kept.append(s)
    return sorted(kept)
