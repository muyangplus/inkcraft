"""The vectorized move screening must never change the scheduled stroke order."""

from __future__ import annotations

import numpy as np
import pytest

from inkcraft.api.schemas import StrokeItem
from inkcraft.gcode import kinematics, min_time_scheduler
from inkcraft.gcode.kinematics import StrokeTimingModel, rdp_simplify


def _random_strokes(seed: int, n: int) -> list[tuple[StrokeItem, np.ndarray]]:
    """Text-like short strokes on a coarse grid, so ties, joins and duplicates all occur."""
    rng = np.random.default_rng(seed)
    out = []
    for i in range(n):
        start = np.round(rng.uniform(0.0, 60.0, size=2), 1)
        arr = np.vstack([start, np.round(start + rng.normal(0.0, 2.0, size=2), 1)])
        out.append((StrokeItem(id=i, block_id="b", kind="text", pts=arr.reshape(-1).tolist()), arr))
    return out


@pytest.mark.parametrize("n", [2, 3, 4, 25, 180])
@pytest.mark.parametrize("park_xy", [None, (0.0, 0.0)])
@pytest.mark.parametrize("join_tol", [0.0, 0.15])
def test_screening_matches_exhaustive_scan(monkeypatch, n, park_xy, join_tol):
    timing = StrokeTimingModel(join_tol_mm=join_tol)
    for seed in range(3):
        items = _random_strokes(seed, n)
        fast = min_time_scheduler.schedule_min_time_strokes(
            items, (0.0, 0.0), timing, park_xy=park_xy
        )
        with monkeypatch.context() as m:
            # Report every position as promising: the original exhaustive scalar search.
            m.setattr(
                min_time_scheduler._TourScreen, "_next", lambda self, i, stop, screen: min(i, stop)
            )
            slow = min_time_scheduler.schedule_min_time_strokes(
                items, (0.0, 0.0), timing, park_xy=park_xy
            )
        assert [s.id for s, _ in fast] == [s.id for s, _ in slow]
        assert all(np.array_equal(a, b) for (_, a), (_, b) in zip(fast, slow))
        assert sorted(s.id for s, _ in fast) == list(range(n))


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
