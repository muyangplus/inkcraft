"""The stroke tour keeps every stroke, ends at a sound local optimum, and never looks past a nearer endpoint."""

from __future__ import annotations

from itertools import permutations, product
import math

import numpy as np
import pytest

from inkcraft.api.schemas import StrokeItem
from inkcraft.gcode import kinematics
from inkcraft.gcode.kinematics import StrokeTimingModel, rdp_simplify, trapezoidal_time_s
from inkcraft.gcode.min_time_scheduler import nearest_endpoints, schedule_min_time_strokes

Strokes = list[tuple[StrokeItem, np.ndarray]]


def _random_strokes(seed: int, n: int) -> Strokes:
    """Text-like short strokes on a coarse grid, so ties, joins and duplicates all occur."""
    rng = np.random.default_rng(seed)
    out = []
    for i in range(n):
        start = np.round(rng.uniform(0.0, 60.0, size=2), 1)
        arr = np.vstack([start, np.round(start + rng.normal(0.0, 2.0, size=2), 1)])
        out.append((StrokeItem(id=i, block_id="b", kind="text", pts=arr.reshape(-1).tolist()), arr))
    return out


def _pen_up_time(
    arrays: list[np.ndarray], timing: StrokeTimingModel, park_xy: tuple[float, float] | None
) -> float:
    """Time between strokes, worked out without any of the scheduler's shortcuts."""
    total = timing.travel_time_s(math.dist((0.0, 0.0), arrays[0][0]))
    for a, b in zip(arrays, arrays[1:]):
        gap = math.dist(a[-1], b[0])
        if gap <= timing.join_tol_mm:
            total += trapezoidal_time_s(gap, timing.feed_draw, timing.xy_accel)
        else:
            total += timing.pen_cycle_s + timing.travel_time_s(gap)
    return total + (timing.travel_time_s(math.dist(arrays[-1][-1], park_xy)) if park_xy else 0.0)


@pytest.mark.parametrize("n", [2, 3, 4, 25, 180])
@pytest.mark.parametrize("park_xy", [None, (0.0, 0.0)])
@pytest.mark.parametrize("join_tol", [0.0, 0.15])
def test_every_stroke_is_written_once(n, park_xy, join_tol):
    timing = StrokeTimingModel(join_tol_mm=join_tol)
    for seed in range(3):
        items = _random_strokes(seed, n)
        out = schedule_min_time_strokes(items, (0.0, 0.0), timing, park_xy=park_xy)
        assert sorted(s.id for s, _ in out) == list(range(n))
        for stroke, arr in out:
            original = items[stroke.id][1]
            assert np.array_equal(arr, original) or np.array_equal(arr, original[::-1])
        written = _pen_up_time([arr for _, arr in out], timing, park_xy)
        assert written <= _pen_up_time([arr for _, arr in items], timing, park_xy) + 1e-9


@pytest.mark.parametrize("park_xy", [None, (0.0, 0.0)])
def test_few_strokes_are_ordered_almost_optimally(park_xy):
    timing = StrokeTimingModel()
    found = optimal = 0.0
    for seed in range(12):
        items = _random_strokes(seed, 5)
        out = schedule_min_time_strokes(items, (0.0, 0.0), timing, park_xy=park_xy)
        found += _pen_up_time([arr for _, arr in out], timing, park_xy)
        optimal += min(
            _pen_up_time([items[i][1][::d] for i, d in zip(order, turns)], timing, park_xy)
            for order in permutations(range(5))
            for turns in product((1, -1), repeat=5)
        )
    assert found <= optimal * 1.02


def test_long_runs_of_touching_strokes_are_joined():
    """A polyline cut up and shuffled costs one pen cycle only once it is put back in order."""
    timing = StrokeTimingModel()
    xs = np.arange(0.0, 41.0)
    pieces = [np.array([[a, 5.0], [b, 5.0]]) for a, b in zip(xs, xs[1:])]
    order = np.random.default_rng(1).permutation(len(pieces))
    items = [
        (StrokeItem(id=i, block_id="b", kind="text", pts=pieces[p].reshape(-1).tolist()), pieces[p])
        for i, p in enumerate(order)
    ]
    out = schedule_min_time_strokes(items, (0.0, 0.0), timing)
    assert all(np.array_equal(a[-1], b[0]) for (_, a), (_, b) in zip(out, out[1:]))


@pytest.mark.parametrize("layout", ["lines", "scattered", "one_row", "duplicates", "two_clusters"])
@pytest.mark.parametrize("n", [2, 9, 150])
def test_nearest_endpoints_match_a_full_search(layout, n):
    rng = np.random.default_rng(5)
    points = rng.uniform(0.0, 200.0, size=(2 * n, 2))
    if layout == "lines":
        points[:, 1] = np.round(points[:, 1] / 9.0) * 9.0
    elif layout == "one_row":
        points[:, 1] = 3.0
    elif layout == "duplicates":
        points = np.round(points / 50.0) * 50.0
    elif layout == "two_clusters":
        points[:n] *= 0.001
    near, dist = nearest_endpoints(points, 6)
    for i in range(2 * n):
        every = np.hypot(*(points - points[i]).T)
        others = [j for j in range(2 * n) if j >> 1 != i >> 1]
        assert near.shape[1] == min(6, len(others))
        assert set(near[i].tolist()) <= set(others) and len(set(near[i].tolist())) == near.shape[1]
        assert np.allclose(dist[i], every[near[i]])
        assert np.allclose(dist[i], np.sort(every[others])[: near.shape[1]])


def test_scalar_rdp_matches_vectorized(monkeypatch):
    rng = np.random.default_rng(7)
    for n in range(3, 48):
        pts = np.round(np.cumsum(rng.normal(0.0, 0.3, size=(n, 2)), axis=0), 2)
        if n % 5 == 0:
            pts[-1] = pts[0]  # closed loop: zero-length chord
        scalar = rdp_simplify(pts, 0.1)
        with monkeypatch.context() as m:
            m.setattr(kinematics, "_SCALAR_RDP_MAX_POINTS", 0)
            vectorized = rdp_simplify(pts, 0.1)
        assert np.array_equal(scalar, vectorized)
