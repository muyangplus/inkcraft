"""Minimum-writing-time stroke tour scheduler (vectorized NN + flip + 2-opt + Or-opt)."""

from __future__ import annotations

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
    chunk = 256
    for lo in range(0, n, chunk):
        hi = min(n, lo + chunk)
        cs = starts_arr[lo:hi, None, :]
        ce = ends_arr[lo:hi, None, :]
        os_ = starts_arr[None, :, :]
        oe = ends_arr[None, :, :]

        d1 = np.sum((cs - os_) ** 2, axis=2)
        d2 = np.sum((cs - oe) ** 2, axis=2)
        d3 = np.sum((ce - os_) ** 2, axis=2)
        d4 = np.sum((ce - oe) ** 2, axis=2)
        dmin = np.minimum(np.minimum(d1, d2), np.minimum(d3, d4))

        for bi in range(hi - lo):
            row = dmin[bi]
            row[lo + bi] = np.inf
            if k_eff < n - 1:
                idx = np.argpartition(row, k_eff)[:k_eff]
                idx = idx[np.argsort(row[idx])]
            else:
                idx = np.argsort(row)[:k_eff]
            out[lo + bi] = [int(x) for x in idx]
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
    visited = np.zeros(n, dtype=bool)
    tour: list[tuple[int, bool]] = []

    if first_choice is not None:
        idx, rev = first_choice
        visited[idx] = True
        tour.append((idx, rev))
        cur = starts_arr[idx] if rev else ends_arr[idx]
    else:
        cur = np.array(start_xy, dtype=np.float64)

    inf = np.inf
    for _ in range(n - len(tour)):
        ds = np.sum((starts_arr - cur) ** 2, axis=1)
        de = np.sum((ends_arr - cur) ** 2, axis=1)
        ds[visited] = inf
        de[visited] = inf
        best_s = int(np.argmin(ds))
        best_e = int(np.argmin(de))
        if ds[best_s] <= de[best_e]:
            idx, rev = best_s, False
            cur = ends_arr[idx]
        else:
            idx, rev = best_e, True
            cur = starts_arr[idx]
        visited[idx] = True
        tour.append((idx, rev))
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
) -> bool:
    """Pass 2b: candidate-pruned 2-opt subsequence reversal with orientation inversion."""
    n = len(tour)
    improved = False
    for i in range(n - 1):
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
        while i <= n - seg_len and relocs < reloc_cap:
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
    pos_of = [0] * n
    for pos, (idx, _) in enumerate(tour):
        pos_of[idx] = pos

    max_passes = 5 if n <= 1500 else 3
    eps = 1e-5
    for _ in range(max_passes):
        changed = _refine_single_flips(tour, starts, ends, start_xy, park_xy, cost, eps)
        changed |= _refine_two_opt(tour, pos_of, cands, starts, ends, start_xy, park_xy, cost, eps)
        changed |= _refine_or_opt(tour, pos_of, cands, starts, ends, start_xy, park_xy, cost, eps)
        if not changed:
            break

    return [
        (items[idx][0], items[idx][1][::-1].copy() if rev else items[idx][1])
        for idx, rev in tour
    ]
