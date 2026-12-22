"""Give vectorized punctuation, digits and letters back the size and place they have in print."""

from __future__ import annotations

from functools import lru_cache

import numpy as np

from hwbuilder.sheet_gen import fitz
from hwfont_sdk import classify_char

Strokes = list[np.ndarray]

# `vectorize_glyph` stretches every glyph to this extent, whatever its size on paper
VECTORIZED_SPAN_U = 880.0


@lru_cache(maxsize=512)
def printed_ink_box(char: str) -> tuple[float, float, float, float] | None:
    """Size and height above the baseline (y = 800) of a printed character's ink, in glyph units.

    Its left edge is always at 100: glyph advances are measured from the ink, so the blank half of a
    full-width comma would only add a gap.
    """
    if fitz is None or not fitz.Font("china-s").has_glyph(ord(char)):
        return None
    left, scale = 200.0, 0.25
    with fitz.open() as doc:
        page = doc.new_page(width=1600, height=1400)
        page.insert_text(fitz.Point(left, 800), char, fontsize=1000, fontname="china-s")
        pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), colorspace=fitz.csGRAY)
    ink = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.stride)[:, : pix.width] < 128
    ys, xs = np.nonzero(ink)
    if not len(ys):
        return None
    width = (xs.max() + 1 - xs.min()) / scale
    box = (100.0, ys.min() / scale, 100.0 + min(width, 850.0), (ys.max() + 1) / scale)
    return tuple(float(np.clip(v, 0.0, 1000.0)) for v in box)  # type: ignore[return-value]


def fit_box(strokes: Strokes, box: tuple[float, float, float, float]) -> Strokes:
    """Scale and centre strokes inside `box`, keeping their proportions."""
    pts = np.vstack(strokes).astype(np.float64)
    lo, hi = pts.min(axis=0), pts.max(axis=0)
    corner, far = np.asarray(box[:2]), np.asarray(box[2:])
    scale = float(np.min((far - corner) / np.maximum(hi - lo, 1e-6)))
    offset = (corner + far) / 2 - (lo + hi) / 2 * scale
    return [np.clip(np.asarray(s, dtype=np.float64) * scale + offset, 0.0, 1000.0) for s in strokes]


def printed_size(char: str, strokes: Strokes) -> Strokes:
    """Vectorized strokes of a character that is not a hanzi, no longer as large as one."""
    box = None if classify_char(char) == "cjk" else printed_ink_box(char)
    return strokes if box is None or not strokes else fit_box(strokes, box)


def size_ratio(strokes: Strokes) -> float:
    """How large a glyph is next to a full-size one; small ones can only differ by as much less."""
    return min(1.0, max(float(np.ptp(np.vstack(strokes), axis=0).max()), 1.0) / VECTORIZED_SPAN_U)
