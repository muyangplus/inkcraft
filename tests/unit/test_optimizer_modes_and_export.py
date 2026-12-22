"""Path optimizer ordering guarantees and the Float32 path export."""

from __future__ import annotations

import numpy as np
import pytest

from inkcraft.api.schemas import ComposedPage, OptimizeConfig, StrokeItem
from inkcraft.gcode.optimizer import optimize_page
from inkcraft.layout.export import export_page_f32


def _page(strokes: list[StrokeItem]) -> ComposedPage:
    return ComposedPage(page_index=0, width_mm=210, height_mm=297, strokes=strokes)


def _s(i: int, *pts: float, reversible: bool = False, kind: str = "text", block: str = "b") -> StrokeItem:
    return StrokeItem(id=i, block_id=block, kind=kind, reversible=reversible, pts=list(pts))  # type: ignore[arg-type]


def test_none_mode_keeps_order_and_direction_and_drops_collinear_points() -> None:
    src = [_s(0, 90, 90, 95, 90, 100, 90), _s(1, 10, 10, 20, 10), _s(2, 50, 50)]
    out = optimize_page(_page(src), OptimizeConfig(travel="none", join_tol_mm=0)).strokes
    assert [s.pts for s in out] == [[90, 90, 100, 90], [10, 10, 20, 10]]
    assert [s.id for s in out] == [0, 1]


def test_greedy_mode_never_moves_text_strokes() -> None:
    chart = [
        _s(1, 100, 100, 110, 100, reversible=True, kind="chart", block="c"),
        _s(2, 20, 20, 30, 20, reversible=True, kind="chart", block="c"),
        _s(3, 60, 60, 50, 60, reversible=True, kind="chart", block="c"),
    ]
    src = [_s(0, 5, 5, 6, 5), *chart, _s(4, 0, 0, 1, 0)]
    page = _page(src)
    out = optimize_page(page, OptimizeConfig(travel="greedy_2opt", join_tol_mm=0))
    assert out.strokes[0].pts == [5, 5, 6, 5]
    assert out.strokes[-1].pts == [0, 0, 1, 0]

    def segments(strokes: list[StrokeItem]) -> set[frozenset]:
        return {frozenset([tuple(s.pts[:2]), tuple(s.pts[-2:])]) for s in strokes}

    assert segments(out.strokes) == segments(src)  # nothing lost or duplicated
    assert [s.kind for s in out.strokes] == ["text", "chart", "chart", "chart", "text"]
    baseline = optimize_page(page, OptimizeConfig(travel="none", join_tol_mm=0))
    assert out.stats.travel_mm < baseline.stats.travel_mm


@pytest.mark.parametrize("travel", ["none", "greedy_2opt", "min_time"])
def test_optimizer_handles_pages_without_drawable_strokes(travel: str) -> None:
    out = optimize_page(_page([_s(0, 1, 1)]), OptimizeConfig(travel=travel))  # type: ignore[arg-type]
    assert out.strokes == [] and out.stats.stroke_count == 0


def test_f32_export_flags_and_headers() -> None:
    payload, headers = export_page_f32(_page([_s(0, 1, 2, 3, 4, 5, 6), _s(1, 9, 9), _s(2, 7, 8, 9, 10)]))
    data = np.frombuffer(payload, dtype="<f4").reshape(-1, 3)
    assert data[:, 2].tolist() == [0, 1, 2, 0, 2]  # travel-to, draw, stroke end
    assert data[:, :2].tolist() == [[1, 2], [3, 4], [5, 6], [7, 8], [9, 10]]
    assert headers["X-Stroke-Count"] == "2" and headers["X-Seg-Count"] == "3"
    assert export_page_f32(_page([]))[0] == b""
