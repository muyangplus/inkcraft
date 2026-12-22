"""Golden regression for charts: fixed font + fixed seed must reproduce pinned geometry.

After an intended change, regenerate the snapshot and the review sheet, then look at the sheet:

    INKCRAFT_UPDATE_GOLDEN=1 uv run pytest tests/unit/test_chart_golden.py
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import sys
from typing import Any

import numpy as np
import pytest

from hwfont_sdk import HwFontReader
from inkcraft.api.schemas import LayoutConfig
from inkcraft.docparse.docir import ChartData
from inkcraft.layout.chart_renderer import render_chart
from inkcraft.writers.selector import VariantSelector

ROOT = Path(__file__).resolve().parents[2]
GOLDEN_DIR = ROOT / "tests" / "golden"
sys.path.insert(0, str(GOLDEN_DIR))
from chart_corpus import CHARTS  # noqa: E402

FONT = ROOT / "fonts" / "lin_kaishu.hwfont"
SNAPSHOT = GOLDEN_DIR / "charts.json"
SHEET = GOLDEN_DIR / "charts.svg"
UPDATE = os.environ.get("INKCRAFT_UPDATE_GOLDEN") == "1"
TOL_MM = 0.02
BBOX = [20.0, 40.0, 130.0, 110.0]


def _render(name: str) -> tuple[list[np.ndarray], list[str]]:
    fields, mode, hatch = CHARTS[name]
    config = LayoutConfig()
    config.perturb.seed = 42
    config.chart.hatch_style = hatch  # type: ignore[assignment]
    missing: list[Any] = []
    with HwFontReader(FONT) as reader:
        strokes = render_chart(
            ChartData.model_validate(fields),
            bbox_mm=BBOX,
            selector=VariantSelector(reader),
            config=config,
            block_id="chart",
            render_mode=mode,
            missing_out=missing,
        )
    return [np.asarray(s.pts, dtype=np.float64) for s in strokes], [m.char for m in missing]


def _summary(name: str) -> dict[str, Any]:
    """`[x0, y0, x1, y1, length]` per stroke, in mm."""
    strokes, missing = _render(name)
    rows = [
        [round(float(v), 3) for v in (*st.min(axis=0), *st.max(axis=0), np.hypot(*np.diff(st, axis=0).T).sum())]
        for st in strokes
    ]
    return {"missing": missing, "strokes": rows}


def _write_golden() -> None:
    entries = []
    for name in CHARTS:
        item = _summary(name)
        rows = ",\n   ".join(json.dumps(s) for s in item["strokes"])
        entries.append(
            f' "{name}": {{\n  "missing": {json.dumps(item["missing"], ensure_ascii=False)},\n'
            f'  "strokes": [\n   {rows}\n  ]\n }}'
        )
    SNAPSHOT.write_text("{\n" + ",\n".join(entries) + "\n}\n", encoding="utf-8")

    cols, cell_w, cell_h = 4, 120.0, 84.0
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {cols * cell_w:g} {cell_h * -(-len(CHARTS) // cols):g}">',
        '<rect width="100%" height="100%" fill="#fff"/>',
        '<g fill="none" stroke="#123" stroke-width=".35" stroke-linecap="round" stroke-linejoin="round">',
    ]
    labels = []
    for i, name in enumerate(CHARTS):
        x, y = (i % cols) * cell_w + 5.0, (i // cols) * cell_h + 9.0
        for st in _render(name)[0]:
            pts = " ".join(f"{x + px - BBOX[0]:.2f},{y + py - BBOX[1]:.2f}" for px, py in st)
            parts.append(f'<polyline points="{pts}"/>')
        labels.append(f'<text x="{x:g}" y="{y - 4:g}">{name}</text>')
    parts += ["</g>", '<g font-size="3.4" fill="#a33">', *labels, "</g>", "</svg>"]
    SHEET.write_text("\n".join(parts) + "\n", encoding="utf-8")


@pytest.fixture(scope="module")
def golden() -> dict[str, Any]:
    if UPDATE:
        _write_golden()
    return json.loads(SNAPSHOT.read_text(encoding="utf-8"))


def test_snapshot_matches_corpus(golden: dict[str, Any]) -> None:
    assert list(golden) == list(CHARTS)


@pytest.mark.parametrize("name", CHARTS)
def test_chart_matches_golden(name: str, golden: dict[str, Any]) -> None:
    actual, expected = _summary(name), golden[name]
    assert actual["missing"] == expected["missing"]
    assert len(actual["strokes"]) == len(expected["strokes"])
    np.testing.assert_allclose(actual["strokes"], expected["strokes"], rtol=0, atol=TOL_MM)


@pytest.mark.parametrize("name", CHARTS)
def test_chart_stays_in_its_box(name: str) -> None:
    """Ink outside the box would run into the text around the chart."""
    pts = np.vstack(_render(name)[0])
    assert (pts.min(axis=0) >= np.array(BBOX[:2]) - 1.0).all()
    assert (pts.max(axis=0) <= np.array(BBOX[2:]) + 1.0).all()
