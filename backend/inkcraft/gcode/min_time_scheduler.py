"""Minimum-writing-time stroke tour: greedy start, then 2-opt and Or-opt moves between near endpoints."""

from __future__ import annotations

from collections import deque
import math

import numpy as np

from inkcraft.api.schemas import StrokeItem
from inkcraft.gcode.kinematics import StrokeTimingModel

# Endpoints considered as the next stop of each endpoint, nearest first.
_NEIGHBORS = 12
# Longest run of strokes that an Or-opt move carries elsewhere in one piece.
_MAX_CHAIN = 5
# Moves saving less than this many seconds are not worth making; it also guarantees an end.
_MIN_GAIN_S = 1e-6
# Endpoints looked up at a time: few enough for the work arrays to stay in the CPU cache.
_CHUNK = 64


def _dist(a: tuple[float, float], b: tuple[float, float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def nearest_endpoints(points: np.ndarray, k: int = _NEIGHBORS) -> tuple[np.ndarray, np.ndarray]:
    """The ``k`` nearest endpoints of other strokes for each endpoint, and their distances.

    Rows ``2 * i`` and ``2 * i + 1`` of ``points`` are the two ends of stroke ``i``.
    """
    m = len(points)
    k = min(k, m - 2)
    near = np.empty((m, k), dtype=np.intp)
    dist = np.empty((m, k), dtype=np.float64)
    order = np.argsort(points[:, 1], kind="stable")
    xs, ys = points[order, 0], points[order, 1]
    # Most neighbours lie within a few lines of text, so each chunk only looks at a band of the page.
    area = max(1.0, float(np.ptp(xs)) * float(np.ptp(ys)))
    first_reach = math.sqrt(2.0 * k * area / m)
    for lo in range(0, m, _CHUNK):
        rows = np.arange(lo, min(m, lo + _CHUNK))
        reach = first_reach
        while rows.size:
            a = int(np.searchsorted(ys, ys[rows[0]] - reach, side="left"))
            b = int(np.searchsorted(ys, ys[rows[-1]] + reach, side="right"))
            whole = a == 0 and b == m
            if b - a < k + 2 and not whole:
                reach *= 2.0
                continue
            ids = order[a:b]
            dx = xs[rows, None] - xs[None, a:b]
            dy = ys[rows, None] - ys[None, a:b]
            d_sq = dx * dx + dy * dy
            d_sq[(ids[None, :] >> 1) == (order[rows, None] >> 1)] = np.inf
            pick = np.argpartition(d_sq, k - 1, axis=1)[:, :k]
            found = np.take_along_axis(d_sq, pick, axis=1)
            rank = np.argsort(found, axis=1, kind="stable")
            found = np.take_along_axis(found, rank, axis=1)
            # Anything outside the band is farther away than ``reach``.
            done = np.ones(len(rows), dtype=bool) if whole else found[:, -1] <= reach * reach
            target = order[rows[done]]
            near[target] = ids[np.take_along_axis(pick, rank, axis=1)[done]]
            dist[target] = np.sqrt(found[done])
            rows = rows[~done]
            reach *= 2.0
    return near, dist


def greedy_tour(points: np.ndarray, near: list[list[int]], start_xy: tuple[float, float]) -> list[int]:
    """Endpoints at which the strokes are entered, always going on to the nearest one left."""
    m = len(points)
    # Visited strokes are moved to infinity so that argmin skips them.
    xs, ys = points[:, 0].copy(), points[:, 1].copy()
    left = bytearray(b"\x01") * m
    tour: list[int] = []
    cx, cy = start_xy
    nearby: list[int] = []
    for _ in range(m // 2):
        for entry in nearby:
            if left[entry]:
                break
        else:
            dx = xs - cx
            dy = ys - cy
            entry = int((dx * dx + dy * dy).argmin())
        tour.append(entry)
        leave = entry ^ 1
        cx, cy = xs.item(leave), ys.item(leave)
        nearby = near[leave]
        left[entry] = left[leave] = 0
        xs[entry] = ys[entry] = xs[leave] = ys[leave] = np.inf
    return tour


class _LinkTiming:
    """Constants of the trapezoidal timing model, laid out for cheap scalar use."""

    __slots__ = (
        "join_tol",
        "pen_cycle",
        "lifted",
        "d_acc_draw",
        "d_acc_travel",
        "inv_v_draw",
        "inv_v_travel",
        "ramp_draw",
        "ramp_travel",
        "two_over_sqrt_a",
    )

    def __init__(self, timing: StrokeTimingModel) -> None:
        v_draw = max(1.0, timing.feed_draw / 60.0)
        v_travel = max(1.0, timing.feed_travel / 60.0)
        accel = max(10.0, timing.xy_accel)
        self.join_tol = timing.join_tol_mm
        self.pen_cycle = timing.pen_cycle_s
        self.d_acc_draw = (v_draw * v_draw) / accel
        self.d_acc_travel = (v_travel * v_travel) / accel
        self.inv_v_draw = 1.0 / v_draw
        self.inv_v_travel = 1.0 / v_travel
        self.ramp_draw = v_draw / accel
        self.ramp_travel = v_travel / accel
        self.lifted = self.pen_cycle + self.ramp_travel
        self.two_over_sqrt_a = 2.0 / math.sqrt(accel)

    def travel(self, d: float) -> float:
        if d >= self.d_acc_travel:
            return d * self.inv_v_travel + self.ramp_travel
        return self.two_over_sqrt_a * math.sqrt(d)

    def joined(self, d: float) -> float:
        if d >= self.d_acc_draw:
            return d * self.inv_v_draw + self.ramp_draw
        return self.two_over_sqrt_a * math.sqrt(d)

    def link_costs(self, d: np.ndarray) -> np.ndarray:
        """``joined`` or a lifted ``travel``, whichever applies, for an array of distances."""
        slow = self.two_over_sqrt_a * np.sqrt(d)
        lifted = self.pen_cycle + np.where(
            d >= self.d_acc_travel, d * self.inv_v_travel + self.ramp_travel, slow
        )
        joined = np.where(d >= self.d_acc_draw, d * self.inv_v_draw + self.ramp_draw, slow)
        return np.where(d <= self.join_tol, joined, lifted)


class _Tour:
    """Stroke order under improvement.

    ``seq[i]`` is the endpoint at which the i-th stroke is entered; it is left at ``seq[i] ^ 1``.
    Two more points stand for where the pen starts (``m``) and parks (``m + 1``). Every link between
    two points is charged a pen cycle unless the strokes join; the two at the ends are charged one as
    well, which shifts all totals alike and lets the same comparisons serve every link.
    """

    def __init__(
        self,
        seq: list[int],
        points: np.ndarray,
        near: list[list[int]],
        near_cost: list[list[float]],
        start_xy: tuple[float, float],
        park_xy: tuple[float, float] | None,
        timing: StrokeTimingModel,
    ) -> None:
        self.seq = seq
        self.start = len(points)
        self.park = self.start + 1
        self.free_park = park_xy is None
        end = park_xy or (0.0, 0.0)
        self.x = [*points[:, 0].tolist(), start_xy[0], end[0]]
        self.y = [*points[:, 1].tolist(), start_xy[1], end[1]]
        self.near = near
        self.near_cost = near_cost
        self.timing = _LinkTiming(timing)
        self.pos = [0] * len(seq)
        for i, entry in enumerate(seq):
            self.pos[entry >> 1] = i

    def cost(self, u: int, v: int) -> float:
        t = self.timing
        start = self.start
        if u >= start or v >= start:
            if self.free_park and (u == self.park or v == self.park):
                return t.pen_cycle
            dx = self.x[u] - self.x[v]
            dy = self.y[u] - self.y[v]
            return t.pen_cycle + t.travel(math.sqrt(dx * dx + dy * dy))
        dx = self.x[u] - self.x[v]
        dy = self.y[u] - self.y[v]
        d = math.sqrt(dx * dx + dy * dy)
        if d > t.join_tol:
            if d >= t.d_acc_travel:
                return t.lifted + d * t.inv_v_travel
            return t.pen_cycle + t.two_over_sqrt_a * math.sqrt(d)
        return t.joined(d)

    def improve(self) -> None:
        """Apply the best move around each endpoint until none is left."""
        queue = deque(p for entry in self.seq for p in (entry, entry ^ 1))
        # The start and park points stay marked, so they are never queued: they have no neighbours.
        queued = bytearray(b"\x01") * len(self.x)
        while queue:
            u = queue.popleft()
            queued[u] = 0
            touched = self._improve_at(u)
            for p in touched:
                if not queued[p]:
                    queued[p] = 1
                    queue.append(p)

    def _improve_at(self, u: int) -> tuple[int, ...]:
        """Make the best move that links ``u`` to a nearer point; returns the relinked points."""
        seq, pos, cost = self.seq, self.pos, self.cost
        n = len(seq)
        start, park = self.start, self.park
        ku = pos[u >> 1]
        u_entry = seq[ku] == u
        if u_entry:
            link_u = ku
            v = seq[ku - 1] ^ 1 if ku else start
        else:
            link_u = ku + 1
            v = seq[link_u] if link_u < n else park
        c_uv = cost(u, v)
        best = _MIN_GAIN_S
        move: tuple[int, int, int, bool] | None = None  # first, last, insert at (-1: reverse), flip
        touched: tuple[int, ...] = ()
        for w, c_uw in zip(self.near[u], self.near_cost[u]):
            g = c_uv - c_uw
            if g <= _MIN_GAIN_S:
                break
            kw = pos[w >> 1]
            w_entry = seq[kw] == w
            if w_entry:
                link_w = kw
                z = seq[kw - 1] ^ 1 if kw else start
            else:
                link_w = kw + 1
                z = seq[link_w] if link_w < n else park
            if z == u:
                continue
            g_wz = g + cost(w, z)
            flip = u_entry == w_entry
            if flip:
                # 2-opt: reverse everything between the two links.
                gain = g_wz - cost(v, z)
                if gain > best:
                    best = gain
                    lo, hi = (link_u, link_w) if link_u < link_w else (link_w, link_u)
                    move = (lo, hi - 1, -1, True)
                    touched = (u, v, w, z)
            # Or-opt: carry the chain that begins at w to u, or the one that begins at u to w.
            for near_end, k0, entry, target, other, gap in (
                (w, kw, w_entry, link_u, v, z),
                (u, ku, u_entry, link_w, z, v),
            ):
                for length in range(_MAX_CHAIN):
                    if entry:
                        first, last = k0, k0 + length
                        if last >= n or first < target <= last + 1:
                            break
                        tail = seq[last] ^ 1
                        beyond = seq[last + 1] if last + 1 < n else park
                    else:
                        first, last = k0 - length, k0
                        if first < 0 or first <= target <= last:
                            break
                        tail = seq[first]
                        beyond = seq[first - 1] ^ 1 if first else start
                    gain = g_wz + cost(tail, beyond) - cost(tail, other) - cost(gap, beyond)
                    if gain > best:
                        best = gain
                        move = (first, last, target, flip)
                        touched = (u, v, w, z, tail, beyond)
        if move is not None:
            self._apply(*move)
        return touched

    def _apply(self, first: int, last: int, target: int, flip: bool) -> None:
        seq, pos = self.seq, self.pos
        block = seq[first : last + 1]
        if flip:
            block = [p ^ 1 for p in reversed(block)]
        if target < 0:
            seq[first : last + 1] = block
            lo, hi = first, last + 1
        elif target <= first:
            seq[target : last + 1] = block + seq[target:first]
            lo, hi = target, last + 1
        else:
            seq[first:target] = seq[last + 1 : target] + block
            lo, hi = first, target
        for i in range(lo, hi):
            pos[seq[i] >> 1] = i


def schedule_min_time_strokes(
    items: list[tuple[StrokeItem, np.ndarray]],
    start_xy: tuple[float, float],
    timing: StrokeTimingModel,
    *,
    park_xy: tuple[float, float] | None = None,
) -> list[tuple[StrokeItem, np.ndarray]]:
    """Order and orient strokes for the shortest writing time: trapezoidal travel plus pen cycles."""
    n = len(items)
    if n <= 1:
        if n == 1:
            item, arr = items[0]
            p0 = (float(arr[0, 0]), float(arr[0, 1]))
            p1 = (float(arr[-1, 0]), float(arr[-1, 1]))
            c_fwd = timing.travel_time_s(_dist(start_xy, p0))
            c_rev = timing.travel_time_s(_dist(start_xy, p1))
            if park_xy is not None:
                c_fwd += timing.travel_time_s(_dist(p1, park_xy))
                c_rev += timing.travel_time_s(_dist(p0, park_xy))
            if c_rev + 1e-6 < c_fwd:
                return [(item, arr[::-1].copy())]
        return items

    points = np.array([arr[end] for _, arr in items for end in (0, -1)], dtype=np.float64)
    near_arr, near_dist = nearest_endpoints(points)
    near = near_arr.tolist()
    tour = _Tour(
        greedy_tour(points, near, start_xy),
        points,
        near,
        _LinkTiming(timing).link_costs(near_dist).tolist(),
        start_xy,
        park_xy,
        timing,
    )
    tour.improve()
    return [
        (items[entry >> 1][0], items[entry >> 1][1][::-1].copy() if entry & 1 else items[entry >> 1][1])
        for entry in tour.seq
    ]
