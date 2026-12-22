"""Minimum-writing-time stroke tour scheduler (vectorized NN + flip + 2-opt + Or-opt)."""

from __future__ import annotations

from collections.abc import Callable
import math

import numpy as np

from inkcraft.api.schemas import StrokeItem
from inkcraft.gcode.kinematics import StrokeTimingModel


def _dist(a: tuple[float, float], b: tuple[float, float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def build_candidate_neighbors(
    starts_arr: np.ndarray,
    ends_arr: np.ndarray,
    k: int = 36,
) -> list[list[int]]:
    """Find top-k spatially nearest neighbor strokes per stroke via chunked vectorized NumPy."""
    n = len(starts_arr)
    if n <= 1:
        return [[] for _ in range(n)]
    k_eff = min(n - 1, k)
    out: list[list[int]] = [[] for _ in range(n)]
    chunk = 64  # small enough for the work arrays to stay in the CPU cache
    work = np.empty((3, min(n, chunk), n), dtype=np.float64)
    for lo in range(0, n, chunk):
        hi = min(n, lo + chunk)
        dmin, dx, dy = work[:, : hi - lo]
        dmin.fill(np.inf)
        for own in (starts_arr[lo:hi], ends_arr[lo:hi]):
            for other in (starts_arr, ends_arr):
                np.subtract(own[:, 0, None], other[None, :, 0], out=dx)
                np.subtract(own[:, 1, None], other[None, :, 1], out=dy)
                np.multiply(dx, dx, out=dx)
                np.multiply(dy, dy, out=dy)
                np.add(dx, dy, out=dx)
                np.minimum(dmin, dx, out=dmin)

        dmin[np.arange(hi - lo), np.arange(lo, hi)] = np.inf
        if k_eff < n - 1:
            idx = np.argpartition(dmin, k_eff, axis=1)[:, :k_eff]
            order = np.argsort(np.take_along_axis(dmin, idx, axis=1), axis=1)
            idx = np.take_along_axis(idx, order, axis=1)
        else:
            idx = np.argsort(dmin, axis=1)[:, :k_eff]
        out[lo:hi] = idx.tolist()
    return out


def greedy_nn_tour(
    starts_arr: np.ndarray,
    ends_arr: np.ndarray,
    start_xy: tuple[float, float],
    first_choice: tuple[int, bool] | None = None,
) -> list[tuple[int, bool]]:
    """Vectorized greedy nearest-neighbor tour with bidirectional stroke orientation."""
    n = len(starts_arr)
    if n == 0:
        return []
    # Visited strokes are moved to infinity so argmin skips them without masking.
    sx, sy = starts_arr[:, 0].copy(), starts_arr[:, 1].copy()
    ex, ey = ends_arr[:, 0].copy(), ends_arr[:, 1].copy()
    tour: list[tuple[int, bool]] = []
    cx, cy = float(start_xy[0]), float(start_xy[1])

    def visit(idx: int, rev: bool) -> None:
        nonlocal cx, cy
        tour.append((idx, rev))
        cx, cy = (sx.item(idx), sy.item(idx)) if rev else (ex.item(idx), ey.item(idx))
        sx[idx] = sy[idx] = ex[idx] = ey[idx] = np.inf

    if first_choice is not None:
        visit(*first_choice)
    for _ in range(n - len(tour)):
        dx = sx - cx
        dy = sy - cy
        ds = dx * dx + dy * dy
        dx = ex - cx
        dy = ey - cy
        de = dx * dx + dy * dy
        best_s = int(ds.argmin())
        best_e = int(de.argmin())
        if ds[best_s] <= de[best_e]:
            visit(best_s, False)
        else:
            visit(best_e, True)
    return tour


class _FastCostEval:
    """Precomputed scalar evaluator for inter-stroke and boundary travel costs."""

    __slots__ = (
        "join_tol_sq",
        "pen_cycle",
        "d_acc_draw",
        "d_acc_travel",
        "inv_v_draw",
        "inv_v_travel",
        "v_draw_over_a",
        "v_travel_over_a",
        "two_over_sqrt_a",
    )

    def __init__(self, timing: StrokeTimingModel) -> None:
        join_tol = timing.join_tol_mm
        self.join_tol_sq = join_tol * join_tol
        self.pen_cycle = timing.pen_cycle_s
        v_draw = max(1.0, timing.feed_draw / 60.0)
        v_travel = max(1.0, timing.feed_travel / 60.0)
        accel = max(10.0, timing.xy_accel)
        self.d_acc_draw = (v_draw * v_draw) / accel
        self.d_acc_travel = (v_travel * v_travel) / accel
        self.inv_v_draw = 1.0 / v_draw
        self.inv_v_travel = 1.0 / v_travel
        self.v_draw_over_a = v_draw / accel
        self.v_travel_over_a = v_travel / accel
        self.two_over_sqrt_a = 2.0 / math.sqrt(accel)

    def travel_only(self, a: tuple[float, float], b: tuple[float, float]) -> float:
        """Pure pen-up rapid travel time (no micro-join pen-cycle discount at start/park)."""
        dx = a[0] - b[0]
        dy = a[1] - b[1]
        d_sq = dx * dx + dy * dy
        if d_sq <= 1e-12:
            return 0.0
        d = math.sqrt(d_sq)
        if d >= self.d_acc_travel:
            return d * self.inv_v_travel + self.v_travel_over_a
        return self.two_over_sqrt_a * math.sqrt(d)

    def transition(self, a: tuple[float, float], b: tuple[float, float]) -> float:
        """Inter-stroke transition cost: continuous draw if within join_tol, else lift+travel."""
        dx = a[0] - b[0]
        dy = a[1] - b[1]
        d_sq = dx * dx + dy * dy
        if d_sq <= 1e-12:
            return 0.0
        d = math.sqrt(d_sq)
        if d_sq <= self.join_tol_sq:
            if d >= self.d_acc_draw:
                return d * self.inv_v_draw + self.v_draw_over_a
            return self.two_over_sqrt_a * math.sqrt(d)
        if d >= self.d_acc_travel:
            return self.pen_cycle + d * self.inv_v_travel + self.v_travel_over_a
        return self.pen_cycle + self.two_over_sqrt_a * math.sqrt(d)


# Rows screened per batch: small right after a move (likely more moves), growing while idle.
_MIN_WINDOW = 32
_MAX_WINDOW = 512
# Slack on the screening threshold; the scalar pass below always makes the final decision.
_SCREEN_SLACK = 1e-9


class _TourScreen:
    """Array mirror of the tour that finds the next position where a move may pay off.

    Most positions admit no improving move, so whole windows are evaluated with NumPy and only
    the promising ones are handed to the exact scalar search. Results are identical to scanning
    every position in Python.

    Edge ``k`` joins ``exit_pts[k]`` to ``entry_pts[k]``: edge 0 starts at ``start_xy`` and edge
    ``n`` ends at ``park_xy`` (zero cost when there is no park position).
    """

    def __init__(
        self,
        tour: list[tuple[int, bool]],
        cands_arr: np.ndarray,
        starts_arr: np.ndarray,
        ends_arr: np.ndarray,
        start_xy: tuple[float, float],
        park_xy: tuple[float, float] | None,
        cost: _FastCostEval,
        eps: float,
    ) -> None:
        self.n = n = len(tour)
        self.tour = tour
        self.cands = cands_arr
        self.starts = starts_arr
        self.ends = ends_arr
        self.cost = cost
        self.has_park = park_xy is not None
        self.threshold = eps - _SCREEN_SLACK
        self.order = np.empty(n, dtype=np.intp)
        self.pos = np.empty(n, dtype=np.intp)
        self.exit_pts = np.empty((n + 1, 2), dtype=np.float64)
        self.entry_pts = np.empty((n + 1, 2), dtype=np.float64)
        self.exit_pts[0] = start_xy
        self.entry_pts[n] = park_xy if park_xy is not None else (0.0, 0.0)
        self.edge = np.empty(n + 1, dtype=np.float64)
        self.sync(0, n)

    def sync(self, lo: int, hi: int) -> None:
        """Refresh the mirror after ``tour[lo:hi]`` changed."""
        steps = np.array(self.tour[lo:hi], dtype=np.intp)
        idx = steps[:, 0]
        rev = steps[:, 1:] != 0
        self.order[lo:hi] = idx
        self.pos[idx] = np.arange(lo, hi)
        s, e = self.starts[idx], self.ends[idx]
        self.entry_pts[lo:hi] = np.where(rev, e, s)
        self.exit_pts[lo + 1 : hi + 1] = np.where(rev, s, e)
        k = np.arange(lo, hi + 1)
        self.edge[lo : hi + 1] = self._cost(self.exit_pts[k], self.entry_pts[k], k == 0, k == self.n)

    def _cost(
        self,
        a: np.ndarray,
        b: np.ndarray,
        is_start: np.ndarray | None,
        is_park: np.ndarray | None,
    ) -> np.ndarray:
        """Vectorized ``transition`` with ``travel_only`` applied on start/park edges."""
        c = self.cost
        dx = a[..., 0] - b[..., 0]
        dy = a[..., 1] - b[..., 1]
        d_sq = dx * dx + dy * dy
        d = np.sqrt(d_sq)
        travel = np.where(
            d >= c.d_acc_travel,
            d * c.inv_v_travel + c.v_travel_over_a,
            c.two_over_sqrt_a * np.sqrt(d),
        )
        out = travel + c.pen_cycle
        near = np.nonzero(d_sq <= c.join_tol_sq)
        if near[0].size:
            dn = d[near]
            out[near] = np.where(
                dn >= c.d_acc_draw,
                dn * c.inv_v_draw + c.v_draw_over_a,
                c.two_over_sqrt_a * np.sqrt(dn),
            )
        if is_start is not None and is_start.any():
            np.copyto(out, travel, where=is_start)
        if is_park is not None and is_park.any():
            np.copyto(out, travel if self.has_park else 0.0, where=is_park)
        out[d_sq <= 1e-12] = 0.0
        return out

    def _next(self, i: int, stop: int, screen: Callable[[np.ndarray], np.ndarray]) -> int:
        window = _MIN_WINDOW
        while i < stop:
            rows = np.arange(i, min(stop, i + window))
            hits = screen(rows)
            first = int(hits.argmax())
            if hits[first]:
                return i + first
            i += len(rows)
            window = min(_MAX_WINDOW, window * 2)
        return stop

    def next_two_opt(self, i: int) -> int:
        """First position ``>= i`` with a possibly improving reversal (``n - 1`` if none)."""
        return self._next(i, self.n - 1, self._screen_two_opt)

    def _screen_two_opt(self, rows: np.ndarray) -> np.ndarray:
        order = self.order
        # Position 0 has no predecessor; reusing its own candidates only repeats checks.
        pool = np.hstack((self.cands[order[rows]], self.cands[order[np.maximum(rows - 1, 0)]]))
        j = self.pos[pool]
        nxt = j + 1
        at_start = np.broadcast_to(rows[:, None] == 0, j.shape)
        gain = (
            self.edge[rows][:, None]
            + self.edge[nxt]
            - self._cost(self.exit_pts[rows][:, None], self.exit_pts[nxt], at_start, None)
            - self._cost(self.entry_pts[rows][:, None], self.entry_pts[nxt], None, nxt == self.n)
        )
        return ((gain > self.threshold) & (j > rows[:, None])).any(axis=1)

    def next_or_opt(self, i: int, seg_len: int) -> int:
        """First position ``>= i`` whose chain may move profitably (``n - seg_len + 1`` if none)."""
        return self._next(i, self.n - seg_len + 1, lambda rows: self._screen_or_opt(rows, seg_len))

    def _screen_or_opt(self, rows: np.ndarray, seg_len: int) -> np.ndarray:
        n = self.n
        after = rows + seg_len
        pool = self.cands[self.order[rows]]
        if seg_len > 1:
            pool = np.hstack((pool, self.cands[self.order[after - 1]]))
        j = self.pos[pool]
        k = np.hstack((j, j + 1))  # candidate insertion edges on either side of each neighbour

        rem_gain = (
            self.edge[rows]
            + self.edge[after]
            - self._cost(self.exit_pts[rows], self.entry_pts[after], rows == 0, after == n)
        )
        head = self.entry_pts[rows][:, None]
        tail = self.exit_pts[after][:, None]
        before_pt, after_pt = self.exit_pts[k], self.entry_pts[k]
        is_start, is_park = k == 0, k == n
        ins_fwd = self._cost(before_pt, head, is_start, None) + self._cost(
            tail, after_pt, None, is_park
        )
        ins_rev = self._cost(before_pt, tail, is_start, None) + self._cost(
            head, after_pt, None, is_park
        )
        saving = rem_gain[:, None] + self.edge[k] - np.minimum(ins_fwd, ins_rev)
        inside = (k >= rows[:, None]) & (k <= after[:, None])
        return ((saving > self.threshold) & ~inside).any(axis=1)


def _refine_single_flips(
    tour: list[tuple[int, bool]],
    starts: list[tuple[float, float]],
    ends: list[tuple[float, float]],
    start_xy: tuple[float, float],
    park_xy: tuple[float, float] | None,
    cost: _FastCostEval,
    eps: float,
) -> bool:
    """Pass 2a: try flipping each stroke's direction independently."""
    n = len(tour)
    improved = False
    for i in range(n):
        idx, rev = tour[i]
        cur_en = ends[idx] if rev else starts[idx]
        cur_ex = starts[idx] if rev else ends[idx]
        alt_en, alt_ex = cur_ex, cur_en

        if i == 0:
            cur_c = cost.travel_only(start_xy, cur_en)
            alt_c = cost.travel_only(start_xy, alt_en)
        else:
            p_idx, p_rev = tour[i - 1]
            prev_pt = starts[p_idx] if p_rev else ends[p_idx]
            cur_c = cost.transition(prev_pt, cur_en)
            alt_c = cost.transition(prev_pt, alt_en)

        if i + 1 < n:
            n_idx, n_rev = tour[i + 1]
            nxt_pt = ends[n_idx] if n_rev else starts[n_idx]
            cur_c += cost.transition(cur_ex, nxt_pt)
            alt_c += cost.transition(alt_ex, nxt_pt)
        elif park_xy is not None:
            cur_c += cost.travel_only(cur_ex, park_xy)
            alt_c += cost.travel_only(alt_ex, park_xy)

        if alt_c + eps < cur_c:
            tour[i] = (idx, not rev)
            improved = True
    return improved


def _refine_two_opt(
    tour: list[tuple[int, bool]],
    pos_of: list[int],
    cands: list[list[int]],
    starts: list[tuple[float, float]],
    ends: list[tuple[float, float]],
    start_xy: tuple[float, float],
    park_xy: tuple[float, float] | None,
    cost: _FastCostEval,
    eps: float,
    screen: _TourScreen,
) -> bool:
    """Pass 2b: candidate-pruned 2-opt subsequence reversal with orientation inversion."""
    n = len(tour)
    improved = False
    i = -1
    while (i := screen.next_two_opt(i + 1)) < n - 1:
        at_start = i == 0
        if at_start:
            prev_pt = start_xy
        else:
            p_idx, p_rev = tour[i - 1]
            prev_pt = starts[p_idx] if p_rev else ends[p_idx]

        a_idx, a_rev = tour[i]
        a_entry = ends[a_idx] if a_rev else starts[a_idx]
        d_before_i = cost.travel_only(prev_pt, a_entry) if at_start else cost.transition(prev_pt, a_entry)

        nbr_pool = cands[a_idx] if at_start else (cands[a_idx] + cands[tour[i - 1][0]])
        seen_j: set[int] = set()
        for nb in nbr_pool:
            j = pos_of[nb]
            if j <= i or j in seen_j:
                continue
            seen_j.add(j)

            b_idx, b_rev = tour[j]
            b_exit = starts[b_idx] if b_rev else ends[b_idx]
            old_c = d_before_i
            new_c = cost.travel_only(prev_pt, b_exit) if at_start else cost.transition(prev_pt, b_exit)

            if j + 1 < n:
                n_idx, n_rev = tour[j + 1]
                nxt_pt = ends[n_idx] if n_rev else starts[n_idx]
                old_c += cost.transition(b_exit, nxt_pt)
                new_c += cost.transition(a_entry, nxt_pt)
            elif park_xy is not None:
                old_c += cost.travel_only(b_exit, park_xy)
                new_c += cost.travel_only(a_entry, park_xy)

            if new_c + eps < old_c:
                tour[i : j + 1] = [(s_i, not s_r) for s_i, s_r in reversed(tour[i : j + 1])]
                for p in range(i, j + 1):
                    pos_of[tour[p][0]] = p
                screen.sync(i, j + 1)
                improved = True
                a_idx, a_rev = tour[i]
                a_entry = ends[a_idx] if a_rev else starts[a_idx]
                d_before_i = (
                    cost.travel_only(prev_pt, a_entry)
                    if at_start
                    else cost.transition(prev_pt, a_entry)
                )
    return improved


def _refine_or_opt(
    tour: list[tuple[int, bool]],
    pos_of: list[int],
    cands: list[list[int]],
    starts: list[tuple[float, float]],
    ends: list[tuple[float, float]],
    start_xy: tuple[float, float],
    park_xy: tuple[float, float] | None,
    cost: _FastCostEval,
    eps: float,
    screen: _TourScreen,
) -> bool:
    """Pass 2c: candidate-pruned Or-opt relocating 1- and 2-stroke chains."""
    n = len(tour)
    improved = False

    def entry_pt(step: tuple[int, bool]) -> tuple[float, float]:
        return ends[step[0]] if step[1] else starts[step[0]]

    def exit_pt(step: tuple[int, bool]) -> tuple[float, float]:
        return starts[step[0]] if step[1] else ends[step[0]]

    def edge_cost(is_start: bool, is_park: bool, a: tuple[float, float], b: tuple[float, float] | None) -> float:
        if b is None:
            return 0.0
        if is_start or is_park:
            return cost.travel_only(a, b)
        return cost.transition(a, b)

    reloc_cap = max(32, n * 4)
    for seg_len in (1, 2):
        if n <= seg_len + 1:
            continue
        i = 0
        relocs = 0
        while relocs < reloc_cap:
            i = screen.next_or_opt(i, seg_len)
            if i > n - seg_len:
                break
            seg_first = tour[i]
            seg_last = tour[i + seg_len - 1]
            at_start = i == 0
            prev_i = start_xy if at_start else exit_pt(tour[i - 1])
            has_after_i = (i + seg_len) < n
            after_i = entry_pt(tour[i + seg_len]) if has_after_i else park_xy

            rem_old = edge_cost(at_start, False, prev_i, entry_pt(seg_first)) + edge_cost(
                False, not has_after_i, exit_pt(seg_last), after_i
            )
            rem_new = edge_cost(at_start, not has_after_i, prev_i, after_i)
            rem_gain = rem_old - rem_new

            f_entry = entry_pt(seg_first)
            f_exit = exit_pt(seg_last)
            r_entry, r_exit = f_exit, f_entry

            best_saving = eps
            best_target_pos = -1
            best_flip = False

            pool = cands[seg_first[0]] if seg_len == 1 else (cands[seg_first[0]] + cands[seg_last[0]])
            checked_pos: set[int] = set()
            for nb in pool:
                j = pos_of[nb]
                for ins_after in (j, j - 1):
                    if ins_after in checked_pos or (i - 1 <= ins_after < i + seg_len):
                        continue
                    if ins_after < -1 or ins_after >= n:
                        continue
                    checked_pos.add(ins_after)

                    ins_at_start = ins_after == -1
                    ins_has_after = (ins_after + 1) < n
                    p_before = start_xy if ins_at_start else exit_pt(tour[ins_after])
                    p_after = entry_pt(tour[ins_after + 1]) if ins_has_after else park_xy
                    edge_old = edge_cost(ins_at_start, not ins_has_after, p_before, p_after)

                    ins_fwd = edge_cost(ins_at_start, False, p_before, f_entry) + edge_cost(
                        False, not ins_has_after, f_exit, p_after
                    )
                    sav_fwd = rem_gain - (ins_fwd - edge_old)
                    if sav_fwd > best_saving:
                        best_saving = sav_fwd
                        best_target_pos = ins_after
                        best_flip = False

                    ins_rev = edge_cost(ins_at_start, False, p_before, r_entry) + edge_cost(
                        False, not ins_has_after, r_exit, p_after
                    )
                    sav_rev = rem_gain - (ins_rev - edge_old)
                    if sav_rev > best_saving:
                        best_saving = sav_rev
                        best_target_pos = ins_after
                        best_flip = True

            if best_target_pos != -1:
                block = tour[i : i + seg_len]
                if best_flip:
                    block = [(s_i, not s_r) for s_i, s_r in reversed(block)]
                del tour[i : i + seg_len]
                insert_idx = best_target_pos + 1
                if best_target_pos >= i + seg_len:
                    insert_idx -= seg_len
                tour[insert_idx:insert_idx] = block
                lo_u = min(i, insert_idx)
                hi_u = max(i + seg_len, insert_idx + seg_len)
                for p in range(lo_u, min(n, hi_u)):
                    pos_of[tour[p][0]] = p
                screen.sync(lo_u, min(n, hi_u))
                improved = True
                relocs += 1
            else:
                i += 1
    return improved


def schedule_min_time_strokes(
    items: list[tuple[StrokeItem, np.ndarray]],
    start_xy: tuple[float, float],
    timing: StrokeTimingModel,
    *,
    park_xy: tuple[float, float] | None = None,
) -> list[tuple[StrokeItem, np.ndarray]]:
    """Global minimum-writing-time scheduler minimizing trapezoidal travel + pen-cycle time."""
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

    starts = [(float(arr[0, 0]), float(arr[0, 1])) for _, arr in items]
    ends = [(float(arr[-1, 0]), float(arr[-1, 1])) for _, arr in items]
    starts_arr = np.asarray(starts, dtype=np.float64)
    ends_arr = np.asarray(ends, dtype=np.float64)
    cost = _FastCostEval(timing)

    def tour_time(t: list[tuple[int, bool]]) -> float:
        i0, r0 = t[0]
        total = cost.travel_only(start_xy, ends[i0] if r0 else starts[i0])
        prev = starts[i0] if r0 else ends[i0]
        for idx, rev in t[1:]:
            total += cost.transition(prev, ends[idx] if rev else starts[idx])
            prev = starts[idx] if rev else ends[idx]
        if park_xy is not None:
            total += cost.travel_only(prev, park_xy)
        return total

    tour = greedy_nn_tour(starts_arr, ends_arr, start_xy)
    best_t = tour_time(tour)

    first_alt = (tour[0][0], not tour[0][1])
    tour_alt = greedy_nn_tour(starts_arr, ends_arr, start_xy, first_choice=first_alt)
    if tour_time(tour_alt) + 1e-6 < best_t:
        tour = tour_alt

    cands = build_candidate_neighbors(starts_arr, ends_arr, k=20 if n <= 2000 else 16)
    cands_arr = np.asarray(cands, dtype=np.intp)
    pos_of = [0] * n
    for pos, (idx, _) in enumerate(tour):
        pos_of[idx] = pos

    max_passes = 5 if n <= 1500 else 3
    eps = 1e-5
    for _ in range(max_passes):
        changed = _refine_single_flips(tour, starts, ends, start_xy, park_xy, cost, eps)
        screen = _TourScreen(tour, cands_arr, starts_arr, ends_arr, start_xy, park_xy, cost, eps)
        changed |= _refine_two_opt(
            tour, pos_of, cands, starts, ends, start_xy, park_xy, cost, eps, screen
        )
        changed |= _refine_or_opt(
            tour, pos_of, cands, starts, ends, start_xy, park_xy, cost, eps, screen
        )
        if not changed:
            break

    return [
        (items[idx][0], items[idx][1][::-1].copy() if rev else items[idx][1])
        for idx, rev in tour
    ]
