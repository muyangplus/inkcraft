"""Single-line path optimizer façade: RDP simplification, travel scheduling, micro-join, and bounds check."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

import numpy as np

from inkcraft.api.schemas import ComposedPage, OptimizeConfig, PageStats, StrokeItem
from inkcraft.gcode.kinematics import (
    StrokeTimingModel,
    WorkspaceBoundsError,
    check_bounds,
    compute_stats_and_bbox,
    rdp_simplify,
    stroke_draw_time_s,
    trapezoidal_time_s,
)
from inkcraft.gcode.min_time_scheduler import (
    greedy_nn_tour,
    schedule_min_time_strokes,
)

if TYPE_CHECKING:
    from inkcraft.api.schemas import MachineProfile


def _dist(a: tuple[float, float], b: tuple[float, float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _optimize_reversible_group(
    items: list[tuple[StrokeItem, np.ndarray]],
    start_xy: tuple[float, float],
    *,
    do_2opt: bool = True,
    timing: StrokeTimingModel | None = None,
) -> list[tuple[StrokeItem, np.ndarray]]:
    """Greedy nearest-neighbor + 2-opt travel minimization for reversible strokes."""
    if timing is not None and do_2opt:
        return schedule_min_time_strokes(items, start_xy, timing, park_xy=None)

    n = len(items)
    if n <= 1:
        if n == 1:
            item, arr = items[0]
            d_fwd = _dist(start_xy, (float(arr[0, 0]), float(arr[0, 1])))
            d_rev = _dist(start_xy, (float(arr[-1, 0]), float(arr[-1, 1])))
            if d_rev + 1e-6 < d_fwd:
                return [(item, arr[::-1].copy())]
        return items

    starts = [(float(arr[0, 0]), float(arr[0, 1])) for _, arr in items]
    ends = [(float(arr[-1, 0]), float(arr[-1, 1])) for _, arr in items]
    tour = greedy_nn_tour(
        np.asarray(starts, dtype=np.float64),
        np.asarray(ends, dtype=np.float64),
        start_xy,
    )
    return [
        (items[idx][0], items[idx][1][::-1].copy() if rev else items[idx][1])
        for idx, rev in tour
    ]


def _join_strokes(
    items: list[tuple[StrokeItem, np.ndarray]],
    join_tol_mm: float,
    *,
    same_block_only: bool = True,
) -> list[tuple[StrokeItem, np.ndarray]]:
    """Merge consecutive strokes whose end->start gap <= join_tol_mm to avoid pen lifts."""
    if not items or join_tol_mm <= 0.0:
        return items
    merged: list[tuple[StrokeItem, np.ndarray]] = [items[0]]
    for item, arr in items[1:]:
        prev_item, prev_arr = merged[-1]
        gap = _dist(
            (float(prev_arr[-1, 0]), float(prev_arr[-1, 1])),
            (float(arr[0, 0]), float(arr[0, 1])),
        )
        can_join = gap <= join_tol_mm and (
            not same_block_only
            or (prev_item.kind == item.kind and prev_item.block_id == item.block_id)
        )
        if can_join:
            if gap < 1e-4:
                combined = np.vstack([prev_arr, arr[1:]])
            else:
                combined = np.vstack([prev_arr, arr])
            merged[-1] = (prev_item, combined)
        else:
            merged.append((item, arr))
    return merged


def _schedule_preserving_non_reversible(
    simplified: list[tuple[StrokeItem, np.ndarray]],
    cfg: OptimizeConfig,
    timing: StrokeTimingModel,
    start_xy: tuple[float, float] = (0.0, 0.0),
) -> list[tuple[StrokeItem, np.ndarray]]:
    """Preserve exact order/direction of non-reversible strokes while optimizing reversible runs."""
    output_pairs: list[tuple[StrokeItem, np.ndarray]] = []
    cur_xy = start_xy
    i = 0
    total = len(simplified)
    while i < total:
        s_item, arr = simplified[i]
        if not s_item.reversible or cfg.travel == "none":
            output_pairs.append((s_item, arr))
            cur_xy = (float(arr[-1, 0]), float(arr[-1, 1]))
            i += 1
            continue

        group: list[tuple[StrokeItem, np.ndarray]] = [(s_item, arr)]
        j = i + 1
        while j < total:
            nxt_item, nxt_arr = simplified[j]
            if (
                nxt_item.reversible
                and nxt_item.block_id == s_item.block_id
                and nxt_item.kind == s_item.kind
            ):
                group.append((nxt_item, nxt_arr))
                j += 1
            else:
                break

        if cfg.travel == "greedy_2opt":
            group = _optimize_reversible_group(group, cur_xy, do_2opt=True, timing=timing)
        if cfg.join_tol_mm > 0.0:
            group = _join_strokes(group, cfg.join_tol_mm, same_block_only=True)

        output_pairs.extend(group)
        if group:
            last_arr = group[-1][1]
            cur_xy = (float(last_arr[-1, 0]), float(last_arr[-1, 1]))
        i = j
    return output_pairs


def _optimize_strokes(
    simplified: list[tuple[StrokeItem, np.ndarray]],
    cfg: OptimizeConfig,
    timing: StrokeTimingModel,
    *,
    start_xy: tuple[float, float],
    park_xy: tuple[float, float],
) -> list[tuple[StrokeItem, np.ndarray]]:
    """Order and join the strokes of one pen, which starts at ``start_xy`` and ends at ``park_xy``."""
    if cfg.travel == "min_time" and simplified:
        output_pairs = schedule_min_time_strokes(simplified, start_xy, timing, park_xy=park_xy)
        if cfg.join_tol_mm > 0.0:
            output_pairs = _join_strokes(output_pairs, cfg.join_tol_mm, same_block_only=False)
        return output_pairs
    return _schedule_preserving_non_reversible(simplified, cfg, timing, start_xy)


def _add_pen_change_travel(
    stats: PageStats,
    strokes: list[StrokeItem],
    change_xy: tuple[float, float],
    timing: StrokeTimingModel,
) -> None:
    """Count the detours to the pen-change position; waiting for the operator is not included."""
    for prev, nxt in zip(strokes, strokes[1:]):
        if prev.pen == nxt.pen:
            continue
        end, start = (prev.pts[-2], prev.pts[-1]), (nxt.pts[0], nxt.pts[1])
        legs = (_dist(end, change_xy), _dist(change_xy, start))
        direct = _dist(end, start)
        stats.travel_mm = round(stats.travel_mm + sum(legs) - direct, 2)
        stats.est_s = round(
            stats.est_s + sum(timing.travel_time_s(d) for d in legs) - timing.travel_time_s(direct), 2
        )


def optimize_page(
    page: ComposedPage,
    cfg: OptimizeConfig | None = None,
    *,
    profile: MachineProfile | None = None,
) -> ComposedPage:
    """Simplify polylines and optimize stroke order/joining for writing time.

    Modes (``cfg.travel``):
    - ``"min_time"`` (default): global minimum-writing-time planning across all strokes using
      trapezoidal kinematics + pen-cycle cost (bidirectional, 2-opt + Or-opt + micro-gap join).
    - ``"greedy_2opt"``: optimizes ``reversible=True`` runs only while strictly preserving
      order & direction of ``reversible=False`` strokes (text, formula).
    - ``"none"``: RDP simplification only; preserves exact stroke order.

    With several pens each pen's strokes are optimized on their own and stay together. Odd page
    indices go through the pens backwards, so that a page starts with the pen the last one ended with.
    """
    cfg = cfg or OptimizeConfig()
    timing = StrokeTimingModel.from_profile(profile, join_tol_mm=cfg.join_tol_mm)
    park_xy = (
        (float(profile.paper_change_pos_mm.x), float(profile.paper_change_pos_mm.y))
        if profile is not None
        else (0.0, 0.0)
    )

    simplified: list[tuple[StrokeItem, np.ndarray]] = []
    for s in page.strokes:
        if len(s.pts) < 4:
            continue
        raw = np.asarray(s.pts, dtype=np.float64).reshape(-1, 2)
        arr = rdp_simplify(raw, cfg.simplify_tol_mm)
        if len(arr) < 2:
            continue
        simplified.append((s, arr))
    forward = {id(s): arr for s, arr in simplified}

    change_xy = (
        (float(profile.pen_change_pos_mm.x), float(profile.pen_change_pos_mm.y))
        if profile is not None
        else (0.0, 0.0)
    )
    pen_order = sorted({s.pen for s, _ in simplified}, reverse=page.page_index % 2 == 1)
    output_pairs: list[tuple[StrokeItem, np.ndarray]] = []
    for i, pen in enumerate(pen_order):
        output_pairs.extend(
            _optimize_strokes(
                [pair for pair in simplified if pair[0].pen == pen],
                cfg,
                timing,
                start_xy=(0.0, 0.0) if i == 0 else change_xy,
                park_xy=park_xy if i == len(pen_order) - 1 else change_xy,
            )
        )

    final_strokes: list[StrokeItem] = []
    for new_id, (orig, arr) in enumerate(output_pairs):
        flat_pts = [round(v, 3) for v in arr.reshape(-1).tolist()]
        final_strokes.append(
            StrokeItem(
                id=new_id,
                block_id=orig.block_id,
                kind=orig.kind,
                reversible=orig.reversible,
                pts=flat_pts,
                pen=orig.pen,
                # Joined strokes go by the first of them.
                flipped=not np.array_equal(arr[:2], forward[id(orig)][:2]),
            )
        )

    bbox, stats = compute_stats_and_bbox(final_strokes, timing=timing, park_xy=park_xy)
    _add_pen_change_travel(stats, final_strokes, change_xy, timing)
    return ComposedPage(
        page_index=page.page_index,
        width_mm=page.width_mm,
        height_mm=page.height_mm,
        bbox=bbox,
        strokes=final_strokes,
        stats=stats,
        fallback_glyphs=list(page.fallback_glyphs),
        missing_glyphs=list(page.missing_glyphs),
        applied_rule_label=page.applied_rule_label,
        background_id=page.background_id,
        background_opacity=page.background_opacity,
        writer_id=page.writer_id,
        placed_blocks=list(page.placed_blocks),
    )


__all__ = [
    "StrokeTimingModel",
    "WorkspaceBoundsError",
    "check_bounds",
    "optimize_page",
    "rdp_simplify",
    "stroke_draw_time_s",
    "trapezoidal_time_s",
]
