"""Emphasis marks: retraced (bold) strokes, underlines, and dots (着重号)."""

from __future__ import annotations

from collections.abc import Iterable
import unicodedata

import numpy as np

from inkcraft.api.schemas import EmphasisConfig
from inkcraft.layout.perturb import hand_draw_polyline


def _normals(pts: np.ndarray) -> np.ndarray:
    """Unit normal at every point; sharp turns and repeated points take the direction they came from."""
    seg = np.diff(pts, axis=0)
    length = np.hypot(seg[:, 0], seg[:, 1])
    unit = np.zeros_like(seg)
    last = np.array([1.0, 0.0])
    for i, n in enumerate(length):
        if n > 1e-9:
            last = seg[i] / n
        unit[i] = last
    tangent = np.vstack((unit[:1], unit[:-1] + unit[1:], unit[-1:]))
    norm = np.hypot(tangent[:, 0], tangent[:, 1])
    weak = norm < 0.5
    tangent[weak] = np.vstack((unit[:1], unit))[weak]
    norm[weak] = 1.0
    tangent /= norm[:, None]
    return np.column_stack((-tangent[:, 1], tangent[:, 0]))


def retrace(strokes: list[np.ndarray], emphasis: EmphasisConfig) -> list[np.ndarray]:
    """Write every stroke several times side by side, so that a fixed-width pen leaves a wider line.

    The copies are shifted across the stroke: shifting whole characters sideways would leave the
    strokes that run in that direction as thin as before.
    """
    passes = emphasis.bold_passes
    offsets = (np.arange(passes) / (passes - 1) - 0.5) * emphasis.bold_width_mm
    out: list[np.ndarray] = []
    for pts in strokes:
        normals = _normals(pts)
        out.extend(pts + normals * d for d in offsets)
    return out


def takes_dot(ch: str) -> bool:
    return bool(ch) and unicodedata.category(ch[0])[0] in "LN"


class SpanCollector:
    """Joins the underlined stretches of one line."""

    def __init__(self) -> None:
        self.spans: list[list[float]] = []
        self._open = False

    def add(self, start: float, end: float, marked: bool) -> None:
        if marked and self._open:
            self.spans[-1][1] = end
        elif marked:
            self.spans.append([start, end])
        self._open = marked


def underline_strokes(
    spans: Iterable[list[float]], y_mm: float, rng: np.random.Generator, *, jitter_mm: float = 0.12
) -> list[np.ndarray]:
    return [
        hand_draw_polyline(
            np.array([[a, y_mm], [b, y_mm]], dtype=np.float64), jitter_mm, rng, overshoot_mm=0.2, resample_step_mm=2.0
        )
        for a, b in spans
        if b - a > 0.3
    ]


def dot_stroke(x_mm: float, y_mm: float, font_mm: float, rng: np.random.Generator) -> np.ndarray:
    """A short press to the lower right, as a dot is written by hand."""
    size = float(np.clip(0.07 * font_mm, 0.25, 0.8)) * float(rng.uniform(0.85, 1.15))
    dx, dy = 0.35 * size, 0.4 * size
    return np.array([[x_mm - dx, y_mm - dy], [x_mm + dx, y_mm + dy]], dtype=np.float64)
