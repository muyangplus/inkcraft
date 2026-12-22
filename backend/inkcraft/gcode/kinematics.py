"""Kinematic timing model, polyline RDP simplification, bounds checking, and page statistics."""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import TYPE_CHECKING, Any

import numpy as np

from inkcraft.api.schemas import ComposedPage, PageStats, StrokeItem, Vec2

if TYPE_CHECKING:
    from inkcraft.api.schemas import MachineProfile


class WorkspaceBoundsError(ValueError):
    """Raised when strokes or framing bbox exceed MachineProfile.workspace_mm."""

    def __init__(self, message: str, violations: list[dict[str, Any]]) -> None:
        super().__init__(message)
        self.violations = violations


def trapezoidal_time_s(
    dist_mm: float, feed_mm_min: float, accel_mm_s2: float = 1500.0
) -> float:
    """Trapezoidal / triangular velocity profile duration (seconds) for a linear move."""
    if dist_mm <= 1e-9:
        return 0.0
    v_max = max(1.0, feed_mm_min / 60.0)
    a = max(10.0, accel_mm_s2)
    d_accel = (v_max * v_max) / a
    if dist_mm >= d_accel:
        return (dist_mm / v_max) + (v_max / a)
    return 2.0 * math.sqrt(dist_mm / a)


def stroke_draw_time_s(
    pts: list[float] | tuple[float, ...],
    feed_mm_min: float,
    accel_mm_s2: float = 1500.0,
) -> tuple[float, float]:
    """Return ``(draw_mm, time_s)`` for a continuous polyline under GRBL lookahead blending.

    A smooth stroke accelerates once at entry, decelerates once at exit, and only pays a
    proportional corner penalty at sharp direction changes (rather than stopping at every vertex).
    """
    n_floats = len(pts)
    if n_floats < 4:
        return 0.0, 0.0
    total_d = 0.0
    corner_penalty = 0.0
    prev_ux = 0.0
    prev_uy = 0.0
    has_prev = False
    px, py = pts[0], pts[1]
    for i in range(2, n_floats, 2):
        nx, ny = pts[i], pts[i + 1]
        dx = nx - px
        dy = ny - py
        d = math.hypot(dx, dy)
        if d > 1e-6:
            total_d += d
            ux, uy = dx / d, dy / d
            if has_prev:
                # 0 for straight continuation, 1 for 180-deg reversal
                dot = max(-1.0, min(1.0, prev_ux * ux + prev_uy * uy))
                turn = 0.5 * (1.0 - dot)
                if turn > 0.05:
                    corner_penalty += turn
            prev_ux, prev_uy = ux, uy
            has_prev = True
        px, py = nx, ny
    if total_d <= 1e-9:
        return 0.0, 0.0
    v_max = max(1.0, feed_mm_min / 60.0)
    a = max(10.0, accel_mm_s2)
    base_t = trapezoidal_time_s(total_d, feed_mm_min, a)
    corner_t = corner_penalty * min(0.035, (v_max / a) * 0.35)
    return total_d, base_t + corner_t


@dataclass(frozen=True, slots=True)
class StrokeTimingModel:
    """Physical time model for minimum-writing-time stroke scheduling & ETA estimation."""

    feed_draw: float = 2600.0
    feed_travel: float = 6000.0
    xy_accel: float = 1500.0
    pen_cycle_s: float = 0.22  # pen-down + pen-up time saved whenever two strokes join
    join_tol_mm: float = 0.15

    @classmethod
    def from_profile(
        cls,
        profile: MachineProfile | None = None,
        *,
        join_tol_mm: float = 0.15,
        xy_accel: float = 1500.0,
        z_accel: float = 4000.0,
    ) -> StrokeTimingModel:
        if profile is None:
            return cls(join_tol_mm=max(0.0, float(join_tol_mm)), xy_accel=xy_accel)
        pen = profile.pen
        dwell_s = (pen.dwell_ms * 2 + pen.down_delay_ms + pen.up_delay_ms) / 1000.0
        if pen.mode == "z":
            z_dist = abs(float(pen.z_up_mm) - float(pen.z_down_mm))
            z_down = trapezoidal_time_s(z_dist, max(60.0, float(pen.z_feed)), z_accel)
            z_up = trapezoidal_time_s(z_dist, max(60.0, float(pen.z_feed), 6000.0), z_accel)
            pen_cycle = z_down + z_up + dwell_s + 0.015
        else:
            pen_cycle = max(0.02, dwell_s + 0.02)
        return cls(
            feed_draw=max(60.0, float(profile.feed_draw)),
            feed_travel=max(60.0, float(profile.feed_travel)),
            xy_accel=xy_accel,
            pen_cycle_s=pen_cycle,
            join_tol_mm=max(0.0, float(join_tol_mm)),
        )

    def travel_time_s(self, dist_mm: float) -> float:
        """Pure rapid pen-up travel time (used for start-to-first and last-to-park moves)."""
        return trapezoidal_time_s(dist_mm, self.feed_travel, self.xy_accel)

    def transition_time_s(self, dist_mm: float) -> float:
        """Exact time from the end of one stroke to the start of the next."""
        if dist_mm <= self.join_tol_mm:
            return trapezoidal_time_s(dist_mm, self.feed_draw, self.xy_accel)
        return self.pen_cycle_s + trapezoidal_time_s(dist_mm, self.feed_travel, self.xy_accel)


def _dedup_points(pts: np.ndarray, eps: float = 1e-5) -> np.ndarray:
    if len(pts) <= 1:
        return pts
    diffs = pts[1:] - pts[:-1]
    far = np.hypot(diffs[:, 0], diffs[:, 1]) > eps
    if far.all():
        return pts
    keep = np.empty(len(pts), dtype=bool)
    keep[0] = True
    keep[1:] = far
    out = pts[keep]
    if len(out) == 1 and len(pts) >= 2:
        if np.hypot(*(pts[-1] - pts[0])) > 0.0:
            return np.vstack([pts[0], pts[-1]])
    return out


# Below this vertex count plain Python beats NumPy's per-call overhead (typical glyph strokes).
_SCALAR_RDP_MAX_POINTS = 48


def _rdp_keep_scalar(pts: np.ndarray, tol_sq: float) -> list[int]:
    """Scalar twin of the vectorized loop in ``rdp_simplify`` (same arithmetic, same result)."""
    xs = pts[:, 0].tolist()
    ys = pts[:, 1].tolist()
    n = len(xs)
    kept = [0, n - 1]
    stack: list[tuple[int, int]] = [(0, n - 1)]
    while stack:
        start, end = stack.pop()
        if end - start <= 1:
            continue
        x0, y0 = xs[start], ys[start]
        sx, sy = xs[end] - x0, ys[end] - y0
        seg_len_sq = sx * sx + sy * sy
        best = -1.0
        split = start + 1
        for i in range(start + 1, end):
            x, y = xs[i], ys[i]
            if seg_len_sq < 1e-12:
                dx, dy = x - x0, y - y0
            else:
                t = ((x - x0) * sx + (y - y0) * sy) / seg_len_sq
                t = 0.0 if t < 0.0 else 1.0 if t > 1.0 else t
                dx, dy = x - (x0 + t * sx), y - (y0 + t * sy)
            dist_sq = dx * dx + dy * dy
            if dist_sq > best:
                best = dist_sq
                split = i
        if best > tol_sq:
            kept.append(split)
            stack.append((start, split))
            stack.append((split, end))
    kept.sort()
    return kept


def rdp_simplify(pts: np.ndarray, tol: float) -> np.ndarray:
    """Iterative Ramer-Douglas-Peucker polyline simplification."""
    pts = _dedup_points(np.asarray(pts, dtype=np.float64))
    n = len(pts)
    if n <= 2 or tol <= 0.0:
        return pts

    tol_sq = tol * tol
    if n <= _SCALAR_RDP_MAX_POINTS:
        return pts[_rdp_keep_scalar(pts, tol_sq)]

    keep = np.zeros(n, dtype=bool)
    keep[0] = True
    keep[n - 1] = True

    stack: list[tuple[int, int]] = [(0, n - 1)]
    while stack:
        start, end = stack.pop()
        if end - start <= 1:
            continue
        p0 = pts[start]
        p1 = pts[end]
        seg = p1 - p0
        seg_len_sq = float(seg[0] * seg[0] + seg[1] * seg[1])

        sub = pts[start + 1 : end]
        if seg_len_sq < 1e-12:
            d = sub - p0
            dist_sq = d[:, 0] * d[:, 0] + d[:, 1] * d[:, 1]
        else:
            v = sub - p0
            t = np.clip((v[:, 0] * seg[0] + v[:, 1] * seg[1]) / seg_len_sq, 0.0, 1.0)
            proj_x = p0[0] + t * seg[0]
            proj_y = p0[1] + t * seg[1]
            dx = sub[:, 0] - proj_x
            dy = sub[:, 1] - proj_y
            dist_sq = dx * dx + dy * dy

        rel_idx = int(np.argmax(dist_sq))
        if float(dist_sq[rel_idx]) > tol_sq:
            split = start + 1 + rel_idx
            keep[split] = True
            stack.append((start, split))
            stack.append((split, end))

    return pts[keep]


def check_bounds(
    page: ComposedPage,
    workspace_mm: Vec2,
    *,
    tol_mm: float = 0.05,
) -> list[dict[str, Any]]:
    """Return a list of workspace bound violations (empty if all points are in bounds)."""
    violations: list[dict[str, Any]] = []
    max_x = float(workspace_mm.x) + tol_mm
    max_y = float(workspace_mm.y) + tol_mm
    min_x = -tol_mm
    min_y = -tol_mm

    per_block: dict[str, dict[str, Any]] = {}
    for stroke in page.strokes:
        pts = stroke.pts
        if len(pts) < 2:
            continue
        xs = pts[0::2]
        ys = pts[1::2]
        s_min_x, s_max_x = min(xs), max(xs)
        s_min_y, s_max_y = min(ys), max(ys)
        if s_min_x < min_x or s_max_x > max_x or s_min_y < min_y or s_max_y > max_y:
            bid = stroke.block_id or f"stroke_{stroke.id}"
            entry = per_block.get(bid)
            if entry is None:
                per_block[bid] = {
                    "block_id": stroke.block_id,
                    "stroke_id": stroke.id,
                    "min_x": round(s_min_x, 2),
                    "max_x": round(s_max_x, 2),
                    "min_y": round(s_min_y, 2),
                    "max_y": round(s_max_y, 2),
                    "workspace_mm": {"x": workspace_mm.x, "y": workspace_mm.y},
                }
            else:
                entry["min_x"] = round(min(entry["min_x"], s_min_x), 2)
                entry["max_x"] = round(max(entry["max_x"], s_max_x), 2)
                entry["min_y"] = round(min(entry["min_y"], s_min_y), 2)
                entry["max_y"] = round(max(entry["max_y"], s_max_y), 2)

    violations.extend(per_block.values())
    return violations


def compute_stats_and_bbox(
    strokes: list[StrokeItem],
    *,
    timing: StrokeTimingModel | None = None,
    park_xy: tuple[float, float] = (0.0, 0.0),
) -> tuple[list[float], PageStats]:
    """Compute exact page bounding box and kinematic writing statistics."""
    if not strokes:
        return [0.0, 0.0, 0.0, 0.0], PageStats()

    tm = timing or StrokeTimingModel()
    min_x = float("inf")
    min_y = float("inf")
    max_x = float("-inf")
    max_y = float("-inf")
    draw_mm = 0.0
    travel_mm = 0.0
    est_s = 0.0
    prev_end: tuple[float, float] = (0.0, 0.0)
    first_stroke = True

    for s in strokes:
        pts = s.pts
        if len(pts) < 4:
            continue
        x0, y0 = pts[0], pts[1]
        gap = math.hypot(x0 - prev_end[0], y0 - prev_end[1])
        travel_mm += gap
        if first_stroke:
            est_s += tm.travel_time_s(gap) + tm.pen_cycle_s
            first_stroke = False
        elif gap <= 0.02:
            est_s += trapezoidal_time_s(gap, tm.feed_draw, tm.xy_accel)
        else:
            est_s += tm.travel_time_s(gap) + tm.pen_cycle_s

        if x0 < min_x:
            min_x = x0
        if x0 > max_x:
            max_x = x0
        if y0 < min_y:
            min_y = y0
        if y0 > max_y:
            max_y = y0
        s_len, s_t = stroke_draw_time_s(pts, tm.feed_draw, tm.xy_accel)
        draw_mm += s_len
        est_s += s_t
        for i in range(2, len(pts), 2):
            nx, ny = pts[i], pts[i + 1]
            if nx < min_x:
                min_x = nx
            if nx > max_x:
                max_x = nx
            if ny < min_y:
                min_y = ny
            if ny > max_y:
                max_y = ny
        prev_end = (pts[-2], pts[-1])

    if min_x == float("inf"):
        return [0.0, 0.0, 0.0, 0.0], PageStats()

    park_gap = math.hypot(park_xy[0] - prev_end[0], park_xy[1] - prev_end[1])
    est_s += tm.travel_time_s(park_gap)

    bbox = [round(min_x, 2), round(min_y, 2), round(max_x, 2), round(max_y, 2)]
    stats = PageStats(
        draw_mm=round(draw_mm, 2),
        travel_mm=round(travel_mm, 2),
        stroke_count=len(strokes),
        est_s=round(est_s, 2),
    )
    return bbox, stats
