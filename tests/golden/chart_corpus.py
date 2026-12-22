"""Chart samples of the golden regression: ``name -> (ChartData fields, render mode, hatch style)``."""

from __future__ import annotations

from typing import Any

_QUARTERS = ["一季", "二季", "三季", "四季"]
_TWO = [{"name": "A", "values": [12, 28, 19.5, 33]}, {"name": "B", "values": [18, 9, 25, 14]}]
_SHAPES: dict[str, Any] = {
    "chart_type": "vector",
    "extra": {"coord_space": "normalized"},
    "vector_polygons": [
        [(0.1, 0.2), (0.4, 0.2), (0.4, 0.8), (0.1, 0.8)],
        [(0.6, 0.8), (0.75, 0.25), (0.9, 0.8)],
    ],
    "vector_polylines": [[(0.05, 0.9), (0.5, 0.55), (0.95, 0.1)]],
}
_PIE = {"chart_type": "pie", "categories": ["甲", "乙", "丙"], "series": [{"values": [50, 30, 20]}]}


def _bar(**fields: Any) -> dict[str, Any]:
    return {"chart_type": "bar", "categories": _QUARTERS, "series": _TWO[:1], **fields}


CHARTS: dict[str, tuple[dict[str, Any], str, str]] = {
    "bar_outline": (_bar(title="Sales"), "outline", "parallel"),
    "bar_two_series_hatch": (_bar(series=_TWO, x_label="x", y_label="y"), "hatch", "parallel"),
    "bar_crosshatch": (_bar(), "crosshatch", "parallel"),
    "bar_zigzag": (_bar(), "hatch", "zigzag"),
    "bar_sketch": (_bar(), "sketch", "parallel"),
    "bar_negative": (_bar(series=[{"values": [5, -8, 12, -3]}]), "outline", "parallel"),
    "bar_missing_value": (_bar(series=[{"values": [5, 8]}]), "outline", "parallel"),
    "line_one_series": (_bar(chart_type="line", title="y = f(x)"), "outline", "parallel"),
    "line_two_series": (_bar(chart_type="line", series=_TWO), "outline", "parallel"),
    "line_single_point": (
        {"chart_type": "line", "categories": ["1"], "series": [{"values": [7]}]},
        "outline",
        "parallel",
    ),
    "scatter": (
        {
            "chart_type": "scatter",
            "series": [
                {"name": "a", "values": [2, 4, 8, 16], "x_values": [1, 2, 3, 4]},
                {"name": "b", "values": [15, 9, 5, 1], "x_values": [1.5, 2.5, 3.2, 3.9]},
            ],
        },
        "outline",
        "parallel",
    ),
    "pie_outline": (_PIE, "outline", "parallel"),
    "pie_hatch": (_PIE, "hatch", "parallel"),
    "vector_outline": (_SHAPES, "outline", "parallel"),
    "vector_hatch": (_SHAPES, "hatch", "cross"),
    "vector_major_outline": (_SHAPES, "major_outline", "parallel"),
}
