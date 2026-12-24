"""Characters written on a tablet or touch screen, stroke by stroke.

Unlike a scan, the order and direction of the strokes are known, and so are size and place in the
box. Nothing has to be guessed or matched to standard strokes: a character is taken as it was written.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

import numpy as np

from hwbuilder.glyph_size import size_ratio
from hwbuilder.qc_export import QCConfig, VariantCandidate, qc_char_variants, qc_variant
from hwbuilder.supplement import CharReport, SupplementResult, fill_up_variants, hanzi_box_of, natural_variation
from hwfont_sdk import HwFontMeta, HwFontReader, HwFontWriter, classify_char

Strokes = list[np.ndarray]
Box = tuple[float, float, float, float]

# The frame drawn on the writing pad, which a hanzi should fill
PAD_BOX: Box = (60.0, 60.0, 940.0, 940.0)
NEW_FONT_VARIANTS = 4
_ENOUGH_HANZI = 10  # to tell how large somebody writes
_LEFT_EDGE = 100.0  # advances are measured from the ink, see glyph_size.printed_ink_box
_MIN_DIVERSITY_U = 14.0


def problem_with(char: str, strokes: Strokes) -> str | None:
    """Why this cannot become a glyph, or None. Joined-up strokes are fine: they are the writer's own."""
    reasons = {r.split(":")[0] for r in qc_variant(char, strokes).reasons}
    if not reasons:
        return None
    if reasons & {"too_many_points", "too_many_strokes"}:
        return "笔画太多太碎，请重写"
    return "写得太小，请重写"


def _extent(strokes: Strokes) -> tuple[np.ndarray, np.ndarray]:
    pts = np.vstack(strokes)
    return pts.min(axis=0), pts.max(axis=0)


def _inside(strokes: Strokes) -> Strokes:
    """Shrink and shift a glyph that sticks out of the 0..1000 box, keeping its shape."""
    lo, hi = _extent(strokes)
    scale = min(1.0, 1000.0 / max(float((hi - lo).max()), 1e-6))
    size = (hi - lo) * scale
    corner = np.clip((lo + hi) / 2 - size / 2, 0.0, 1000.0 - size)
    return [np.clip((s - lo) * scale + corner, 0.0, 1000.0) for s in strokes]


def place(written: Mapping[str, Sequence[Strokes]], target: Box = PAD_BOX) -> dict[str, list[Strokes]]:
    """Fit what was written on the pad to the size of a font's hanzi.

    All hanzi are scaled alike, so small ones stay smaller than large ones. Everything else was
    written on the baseline of the pad and only moves to the left edge.
    """
    boxes = [_extent(s) for ch, all_ in written.items() if classify_char(ch) == "cjk" for s in all_]
    x0, y0, x1, y1 = PAD_BOX
    if len(boxes) >= _ENOUGH_HANZI:
        half = float(np.median([(hi - lo).max() for lo, hi in boxes])) / 2
        cx, cy = np.median([(lo + hi) / 2 for lo, hi in boxes], axis=0)
        x0, y0, x1, y1 = cx - half, cy - half, cx + half, cy + half
    scale = (target[2] - target[0]) / max(x1 - x0, 1e-6)
    shift = np.array([target[0] + target[2], target[1] + target[3]]) / 2 - np.array([x0 + x1, y0 + y1]) / 2 * scale

    placed: dict[str, list[Strokes]] = {}
    for ch, all_ in written.items():
        if classify_char(ch) == "cjk":
            placed[ch] = [_inside([s * scale + shift for s in strokes]) for strokes in all_]
        else:
            placed[ch] = [
                _inside([s + (_LEFT_EDGE - _extent(strokes)[0][0], 0.0) for s in strokes]) for strokes in all_
            ]
    return placed


def read_handwriting(
    written: Mapping[str, Sequence[Strokes]],
    font: str | Path | None = None,
    *,
    seed: int = 2026,
    progress: Callable[[str, float, str], None] | None = None,
) -> SupplementResult:
    """Checked variants of the characters in `written` that `font` lacks (all of them without a font)."""
    emit = progress or (lambda _stage, _pct, _msg: None)
    existing: set[str] = set()
    auto_generated: set[str] = set()
    target, box = NEW_FONT_VARIANTS, PAD_BOX
    if font is not None:
        with HwFontReader(font) as reader:
            auto_generated = set(reader.auto_generated())
            existing = set(reader.charset()) - auto_generated  # handwriting may replace generated characters
            target = int(np.clip(round(reader.meta.variant_count / max(1, reader.meta.glyph_count)), 1, 8))
        box = hanzi_box_of(Path(font).resolve())

    candidates = {
        ch: [VariantCandidate(strokes=s, source="scan", weight=1.5) for s in all_]
        for ch, all_ in place(written, box).items()
        if ch not in existing
    }
    variation = natural_variation(candidates)
    result = SupplementResult()
    for i, ch in enumerate(written):
        if ch in existing:
            result.reports.append(CharReport(ch, "exists"))
            continue
        emit("qc", 5.0 + 80.0 * i / len(written), f"正在整理：{ch}")
        size = size_ratio(candidates[ch][0].strokes)
        check = {
            "config": QCConfig(min_chamfer_diversity_u=_MIN_DIVERSITY_U * size, max_variants_per_char=target)
        }
        accepted, _ = qc_char_variants(ch, candidates[ch], **check)
        if not accepted:
            detail = problem_with(ch, candidates[ch][0].strokes) or "没有可用的笔画"
            result.reports.append(CharReport(ch, "qc_failed", detail=detail))
            continue
        accepted = fill_up_variants(ch, accepted, target, variation, seed, size, check)
        result.char_variants[ch] = accepted
        result.reports.append(CharReport(ch, "added", variants=len(accepted), replaced=ch in auto_generated))
    return result


def write_font(out: str | Path, meta: HwFontMeta, char_variants: Mapping[str, Sequence[VariantCandidate]]) -> Path:
    """A new font from the result of `read_handwriting`."""
    writer = HwFontWriter(out, meta)
    try:
        for ch, variants in char_variants.items():
            for v in variants:
                writer.add_variant(ch, v.strokes, source=v.source, quality=v.quality, weight=v.weight)
        return writer.finalize()
    except BaseException:
        writer.close()
        Path(out).unlink(missing_ok=True)
        raise
