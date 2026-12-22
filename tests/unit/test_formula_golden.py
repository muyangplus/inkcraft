"""Golden regression for math typesetting: fixed font + fixed seed must reproduce pinned geometry.

After an intended change, regenerate the snapshot and the review sheet, then look at the sheet:

    INKCRAFT_UPDATE_GOLDEN=1 uv run pytest tests/unit/test_formula_golden.py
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
from inkcraft.layout.math_ast import TextNode
from inkcraft.layout.math_parser import parse_latex
from inkcraft.layout.math_symbols import GREEK_AND_SYMBOLS
from inkcraft.layout.math_typesetter import MathLayout, typeset_math
from inkcraft.writers.fallback.hershey import BUILTIN_GLYPHS
from inkcraft.writers.selector import VariantSelector

ROOT = Path(__file__).resolve().parents[2]
GOLDEN_DIR = ROOT / "tests" / "golden"
sys.path.insert(0, str(GOLDEN_DIR))
from formula_corpus import FORMULAS  # noqa: E402

FONT = ROOT / "fonts" / "lin_kaishu.hwfont"
SNAPSHOT = GOLDEN_DIR / "formulas.json"
SHEET = GOLDEN_DIR / "formulas.svg"
UPDATE = os.environ.get("INKCRAFT_UPDATE_GOLDEN") == "1"
TOL_MM = 0.02


def _typeset(latex: str, display: bool = True) -> MathLayout:
    with HwFontReader(FONT) as reader:
        return typeset_math(
            latex,
            VariantSelector(reader),
            font_size_mm=6.0,
            display=display,
            rng=np.random.default_rng(42),
        )


def _summary(ml: MathLayout) -> dict[str, Any]:
    """Box metrics plus `[x0, y0, x1, y1, length]` per stroke, in mm."""
    strokes = []
    for st in ml.strokes:
        length = float(np.hypot(*np.diff(st, axis=0).T).sum())
        strokes.append([round(float(v), 3) for v in (*st.min(axis=0), *st.max(axis=0), length)])
    return {
        "box": [round(v, 3) for v in (ml.width_mm, ml.height_mm, ml.depth_mm)],
        "missing": [m[0] for m in ml.missing],
        "strokes": strokes,
    }


def _write_golden() -> None:
    entries = []
    for name, latex in FORMULAS.items():
        item = _summary(_typeset(latex))
        rows = ",\n   ".join(json.dumps(s) for s in item["strokes"])
        entries.append(
            f' "{name}": {{\n  "latex": {json.dumps(latex, ensure_ascii=False)},\n'
            f'  "box": {json.dumps(item["box"])},\n'
            f'  "missing": {json.dumps(item["missing"], ensure_ascii=False)},\n'
            f'  "strokes": [\n   {rows}\n  ]\n }}'
        )
    SNAPSHOT.write_text("{\n" + ",\n".join(entries) + "\n}\n", encoding="utf-8")

    cols, cell_w, cell_h = 4, 72.0, 30.0
    height = cell_h * -(-len(FORMULAS) // cols)
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {cols * cell_w:g} {height:g}">',
        '<rect width="100%" height="100%" fill="#fff"/>',
        '<g fill="none" stroke="#123" stroke-width=".35" stroke-linecap="round" stroke-linejoin="round">',
    ]
    labels = []
    for i, (name, latex) in enumerate(FORMULAS.items()):
        ml = _typeset(latex)
        x, y = (i % cols) * cell_w + 2.0, (i // cols) * cell_h + 5.0
        scale = min(1.0, (cell_w - 4.0) / ml.width_mm, (cell_h - 6.0) / ml.total_height_mm)
        for st in ml.strokes:
            pts = " ".join(f"{x + px * scale:.2f},{y + (py + ml.height_mm) * scale:.2f}" for px, py in st)
            parts.append(f'<polyline points="{pts}"/>')
        labels.append(f'<text x="{x:g}" y="{y - 1.5:g}">{name}</text>')
    parts += ["</g>", '<g font-size="2.4" fill="#a33">', *labels, "</g>", "</svg>"]
    SHEET.write_text("\n".join(parts) + "\n", encoding="utf-8")


@pytest.fixture(scope="module")
def golden() -> dict[str, Any]:
    if UPDATE:
        _write_golden()
    return json.loads(SNAPSHOT.read_text(encoding="utf-8"))


def test_snapshot_matches_corpus(golden: dict[str, Any]) -> None:
    assert len(FORMULAS) >= 30
    assert {k: v["latex"] for k, v in golden.items()} == FORMULAS


@pytest.mark.parametrize("name", FORMULAS)
def test_formula_matches_golden(name: str, golden: dict[str, Any]) -> None:
    actual, expected = _summary(_typeset(FORMULAS[name])), golden[name]
    assert actual["missing"] == expected["missing"]
    assert actual["box"] == pytest.approx(expected["box"], abs=TOL_MM)
    assert len(actual["strokes"]) == len(expected["strokes"])
    np.testing.assert_allclose(actual["strokes"], expected["strokes"], rtol=0, atol=TOL_MM)


@pytest.mark.parametrize("name", FORMULAS)
@pytest.mark.parametrize("display", [True, False])
def test_formula_ink_stays_in_box(name: str, display: bool) -> None:
    """Line height comes from the box, so ink outside it would run into neighbouring lines."""
    ml = _typeset(FORMULAS[name], display)
    pts = np.vstack(ml.strokes)
    tol = 0.08 * 6.0
    assert pts[:, 0].min() >= -tol and pts[:, 0].max() <= ml.width_mm + tol
    assert pts[:, 1].min() >= -ml.height_mm - tol and pts[:, 1].max() <= ml.depth_mm + tol


@pytest.mark.parametrize("name", FORMULAS)
def test_formula_commands_are_supported(name: str) -> None:
    """An unsupported command degrades to its own name as text, e.g. the word "langle"."""
    allowed = {"sin", "cos", "ln", "log", "公式", "m/s"}

    def walk(node: Any) -> None:
        if isinstance(node, TextNode):
            assert node.text in allowed
        elif isinstance(node, list):
            for item in node:
                walk(item)
        elif hasattr(node, "__dataclass_fields__"):
            for field in node.__dataclass_fields__:
                walk(getattr(node, field))

    walk(parse_latex(FORMULAS[name]))


def _strokes(latex: str, display: bool = True) -> list[list[float]]:
    return _summary(_typeset(latex, display))["strokes"]


@pytest.mark.parametrize(
    ("a", "b"),
    [
        (r"\pm", r"\mp"),
        (r"\equiv", "="),
        (r"\ll", "<"),
        (r"\gg", ">"),
        (r"\propto", r"\sim"),
        (r"\cup", "U"),
        (r"\Rightarrow", r"\to"),
        (r"\hbar", "h"),
        (r"\lfloor x \rfloor", "|x|"),
        (r"\left\lfloor x \right\rfloor", r"\left| x \right|"),
    ],
)
def test_distinct_symbols_are_drawn_differently(a: str, b: str) -> None:
    assert _strokes(a) != _strokes(b)


def test_limits_modifiers() -> None:
    assert _strokes(r"\sum\nolimits_{a}^{b}") != _strokes(r"\sum_{a}^{b}")
    assert _strokes(r"\int\limits_{a}^{b}") != _strokes(r"\int_{a}^{b}")
    assert _strokes(r"\sum\limits_{a}^{b}", display=False) != _strokes(r"\sum_{a}^{b}", display=False)
    assert _strokes(r"\operatorname*{lim}_{x}") == _strokes(r"\lim_{x}")


def test_row_spacing_and_raw_text_commands_are_not_written_out() -> None:
    env = r"\begin{matrix} a \\%s b \end{matrix}"
    assert _strokes(env % "[2pt]") == _strokes(env % "")
    assert _strokes(r"\mathbf\alpha") == _strokes(r"\mathbf{\alpha}")
    assert _strokes(r"\text{a\ b}") == _strokes(r"\text{a b}")
    # A bracket that is content rather than spacing is kept
    assert len(_strokes(env % "[1]")) > len(_strokes(env % ""))


def test_characters_absent_from_font_are_reported_missing() -> None:
    assert [m[0] for m in _typeset(r"\text{速度} + \zeta").missing] == ["速", "度", "ζ"]


@pytest.mark.parametrize("ch", "hmnr2²&β")
def test_builtin_arches_bulge_upwards(ch: str) -> None:
    """The arch of these glyphs once swept through the bottom, turning `n` into `и` and `2` into `z`."""
    top_right = {"2": 200, "²": 200, "&": 200, "β": 200}.get(ch, 400)
    pts = np.array([p for stroke in BUILTIN_GLYPHS[ch][1] for p in stroke])
    arch = pts[(pts[:, 0] > pts[:, 0].min() + 60)]
    assert arch[:, 1].min() <= top_right


def test_every_symbol_command_parses_to_one_character() -> None:
    for cmd, (char, _, _) in GREEK_AND_SYMBOLS.items():
        node = parse_latex(cmd).items[0]
        assert getattr(node, "char", None) == char
