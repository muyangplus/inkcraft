"""Vertical (top-to-bottom) text: glyph orientation, column breaking, stroke emission, and column rules.

Rotated content is laid out in *column space* `(u, v)`: `u` runs down the column and `v` runs to the
left, so `x = -v, y = u`. An ordinary left-to-right line in column space therefore appears on paper
rotated 90° clockwise, and the horizontal helpers can be reused for it unchanged.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
import re

import numpy as np

from inkcraft.api.schemas import EmphasisConfig, MissingGlyphBox, PerturbConfig, RuledConfig
from inkcraft.layout.marks import SpanCollector, dot_stroke, retrace, takes_dot, underline_strokes
from inkcraft.layout.math_typesetter import translate_math_missing, translate_math_strokes
from inkcraft.layout.perturb import (
    LineWaveState,
    connect_inter_glyph_strokes,
    hand_draw_polyline,
    neatness_factors,
    sample_spacing_factor,
    scope_rng,
    transform_glyph_strokes,
)
from inkcraft.layout.shaper import (
    NO_LINE_END,
    NO_LINE_START,
    EmittedStroke,
    ShapedAtom,
    ShapedLine,
    _build_missing_context,
    _line_flat_chars,
)
from inkcraft.writers.selector import ResolvedGlyph, VariantSelector

Box = tuple[float, float, float, float]  # x0, y0, x1, y1

_CORNER_PUNCT = frozenset("，。、；：")  # moved to the upper right of the cell
_ASCII_PUNCT = {",": "，", ".": "。", ";": "；", ":": "：", "!": "！", "?": "？"}
_CENTER_PUNCT = frozenset("？！·•‧")
_CORNER_BRACKETS = frozenset("「」『』")
_ROTATED_CJK = frozenset("（）《》〈〉【】〔〕［］｛｝〖〗—―–‐…‥⋯～〜－＝｜＜＞") | _CORNER_BRACKETS
_QUOTE_TO_BRACKET = {"“": "『", "”": "』", "‘": "「", "’": "」"}
_UNBREAKABLE_PAIRS = frozenset("—―…⋯")
_UPRIGHT_NUMBER = re.compile(r"\d{1,2}\.?")

_LATIN_MID_U = 340.0  # middle of digits and capitals above the baseline, in glyph units
_EM_MID_U = 300.0  # middle of the em box above the baseline
_MAX_BACKTRACK = 8

# Horizontal forms in glyph units; they are rotated like every other bracket. Few writers have them.
_BRACKET_STROKES: dict[str, list[list[tuple[int, int]]]] = {
    "「": [[(430, 230), (180, 230), (180, 720)]],
    "『": [[(430, 170), (130, 170), (130, 720), (240, 720), (240, 280), (430, 280), (430, 170)]],
}
_BRACKET_STROKES["」"] = [[(500 - x, 1000 - y) for x, y in reversed(s)] for s in _BRACKET_STROKES["「"]]
_BRACKET_STROKES["』"] = [[(500 - x, 1000 - y) for x, y in reversed(s)] for s in _BRACKET_STROKES["『"]]
_BRACKET_ADVANCE_U = 560


@dataclass(frozen=True, slots=True)
class ColumnStyle:
    """Metrics shared by all columns of one block on one page."""

    font_mm: float
    scale_x: float  # across the column
    scale_y: float  # along the column
    char_spacing: float
    cell_mm: float | None  # fixed cell height on grid paper
    units_per_em: float
    baseline_u: float

    @property
    def em_mm(self) -> float:
        return self.font_mm / max(1.0, self.units_per_em)

    @property
    def cross_mm(self) -> float:
        return self.font_mm * self.scale_x


@dataclass(slots=True)
class ColumnAtom:
    """A shaped atom plus how it stands in the column."""

    atom: ShapedAtom
    mode: str  # upright, corner, center, rotated, number, math, space, break
    length_mm: float = 0.0


def _ink(glyph: ResolvedGlyph) -> tuple[float, float, float, float] | None:
    if not glyph.strokes:
        return None
    pts = np.vstack(glyph.strokes)
    return (*pts.min(axis=0).tolist(), *pts.max(axis=0).tolist())  # type: ignore[return-value]


def _vertical_bracket(ch: str, selector: VariantSelector, rng: np.random.Generator) -> ResolvedGlyph:
    if selector.has(ch):
        glyph = selector.select(ch, rng)
        if glyph is not None:
            return glyph
    return ResolvedGlyph(
        char=ch,
        advance_u=_BRACKET_ADVANCE_U,
        strokes=[np.array(s, dtype=np.float64) for s in _BRACKET_STROKES[ch]],
        variant_id=None,
        is_fallback=False,
    )


def _is_word(atom: ShapedAtom | None) -> bool:
    return atom is not None and atom.kind == "word"


def _is_non_cjk_text(atom: ShapedAtom | None) -> bool:
    return atom is not None and atom.kind in {"word", "glyph"} and not atom.is_cjk


def _split_number(atom: ShapedAtom) -> list[ShapedAtom]:
    return [replace(atom, kind="glyph", text=g.char, glyphs=[g]) for g in atom.glyphs]


def orient_atoms(
    atoms: Sequence[ShapedAtom], selector: VariantSelector, rng: np.random.Generator
) -> list[ColumnAtom]:
    """Decide for every atom whether it stands upright, moves to the cell corner, or is rotated."""
    out: list[ColumnAtom] = []
    for i, atom in enumerate(atoms):
        if atom.kind in {"space", "math", "break"}:
            out.append(ColumnAtom(atom, atom.kind))
            continue
        prev = atoms[i - 1] if i > 0 else None
        nxt = atoms[i + 1] if i + 1 < len(atoms) else None
        ch = atom.text[:1]

        if atom.kind == "word":
            alone = not _is_non_cjk_text(prev) and not _is_non_cjk_text(nxt)
            is_number = alone and _UPRIGHT_NUMBER.fullmatch(atom.text) is not None
            out.append(ColumnAtom(atom, "number" if is_number else "rotated"))
            continue

        apostrophe = ch == "’" and _is_word(prev) and _is_word(nxt)
        if ch in _QUOTE_TO_BRACKET and not apostrophe:
            glyph = _vertical_bracket(_QUOTE_TO_BRACKET[ch], selector, rng)
            out.append(ColumnAtom(replace(atom, glyphs=[glyph]), "rotated"))
        elif ch in _CORNER_BRACKETS and atom.glyphs and atom.glyphs[0].is_fallback:
            out.append(ColumnAtom(replace(atom, glyphs=[_vertical_bracket(ch, selector, rng)]), "rotated"))
        elif ch in _ASCII_PUNCT and prev is not None and prev.is_cjk:
            # Half-width punctuation typed after Chinese text behaves like its full-width form.
            mode = "corner" if _ASCII_PUNCT[ch] in _CORNER_PUNCT else "center"
            out.append(ColumnAtom(atom, mode))
        elif ch in _CORNER_PUNCT:
            out.append(ColumnAtom(atom, "corner"))
        elif ch in _CENTER_PUNCT:
            out.append(ColumnAtom(atom, "center"))
        elif apostrophe or ch in _ROTATED_CJK or not atom.is_cjk:
            out.append(ColumnAtom(atom, "rotated"))
        else:
            out.append(ColumnAtom(atom, "upright"))
    return out


def _advance_mm(glyph: ResolvedGlyph, style: ColumnStyle) -> float:
    """Length of a rotated glyph along the column."""
    if glyph.advance_u <= 0:
        return 0.0
    if style.cell_mm is not None and glyph.char in _ROTATED_CJK:
        return style.cell_mm
    base = glyph.advance_u * style.em_mm * style.scale_y
    return max(0.2 * style.font_mm, base * (1.0 + style.char_spacing))


def _kerning_mm(selector: VariantSelector, left: str, right: str, style: ColumnStyle) -> float:
    return selector.kerning(left, right) * style.em_mm * style.scale_y if left else 0.0


def measure_atoms(
    items: Sequence[ColumnAtom],
    style: ColumnStyle,
    selector: VariantSelector,
    *,
    max_length_mm: float,
    font_ratio: float = 1.0,
) -> None:
    """Set the length of every atom; `font_ratio` rescales formulas after the font size changed."""
    em_len = style.font_mm * style.scale_y
    for item in items:
        atom = item.atom
        if item.mode == "break":
            continue
        if item.mode == "space":
            item.length_mm = 0.36 * em_len
        elif item.mode == "math" and atom.math is not None:
            scale = atom.math_scale * font_ratio
            scale = min(scale, 0.96 * max_length_mm / max(1e-3, atom.math.width_mm))
            item.atom = replace(atom, math_scale=scale)
            item.length_mm = atom.math.width_mm * scale
        elif item.mode == "rotated":
            prev, total = "", 0.0
            for g in atom.glyphs:
                total += _advance_mm(g, style) + _kerning_mm(selector, prev, g.char, style)
                prev = g.char
            item.length_mm = max(0.0, total)
        elif not atom.glyphs or atom.glyphs[0].advance_u <= 0:
            item.length_mm = 0.0  # characters dropped by the "skip" policy
        elif style.cell_mm is not None:
            item.length_mm = style.cell_mm
        elif item.mode in {"corner", "center"}:
            ink = _ink(atom.glyphs[0])
            ink_h = ink[3] - ink[1] + 150.0 if ink else 0.0
            units = max(float(atom.glyphs[0].advance_u), ink_h) / style.units_per_em
            item.length_mm = units * em_len * (1.0 + style.char_spacing)
        else:
            item.length_mm = max(0.2 * em_len, em_len * (1.0 + style.char_spacing))


def _may_break(before: ColumnAtom, after: ColumnAtom) -> bool:
    a, b = before.atom.text, after.atom.text
    if after.mode != "math" and b and b in NO_LINE_START:
        return False
    if before.mode != "math" and a and a in NO_LINE_END:
        return False
    return not (a and a == b and a in _UNBREAKABLE_PAIRS)


@dataclass(slots=True)
class Column:
    items: list[ColumnAtom]
    is_last: bool  # ends a paragraph or a forced line

    @property
    def natural_mm(self) -> float:
        return sum(it.length_mm for it in self.items)


def take_column(
    items: list[ColumnAtom], start: int, avail_mm: float, style: ColumnStyle
) -> tuple[Column, int]:
    """Fill one column from `items[start:]`, honoring 避头尾; returns the column and the next index.

    A word longer than the whole column is split in place.
    """
    i = start
    while i < len(items) and items[i].mode in {"space", "break"}:
        i += 1
    first = i
    used = 0.0
    while i < len(items) and items[i].mode != "break":
        item = items[i]
        if used + item.length_mm > avail_mm + 1e-6:
            if i > first:
                break
            if item.mode == "rotated" and len(item.atom.glyphs) > 1:
                items[i : i + 1] = [
                    ColumnAtom(a, "rotated", _advance_mm(a.glyphs[0], style)) for a in _split_number(item.atom)
                ]
                continue
        used += item.length_mm
        i += 1

    if i >= len(items) or items[i].mode == "break":
        end, nxt, last = i, i + 1, True
    else:
        end = i
        for cand in range(i, max(first, i - _MAX_BACKTRACK), -1):
            before = cand - 1
            while before > first and items[before].mode == "space":
                before -= 1
            after = cand
            while after < len(items) - 1 and items[after].mode == "space":
                after += 1
            if _may_break(items[before], items[after]):
                end = cand
                break
        nxt, last = end, False
    while end > first and items[end - 1].mode == "space":
        end -= 1
    return Column(items[first:end], last), nxt


def column_cross_extents(items: Sequence[ColumnAtom], style: ColumnStyle) -> tuple[float, float]:
    """Space needed right and left of the column axis; only inline formulas exceed half a character."""
    right = left = 0.5 * style.cross_mm
    shift = _LATIN_MID_U * style.em_mm * style.scale_x
    for item in items:
        if item.mode == "math" and item.atom.math is not None:
            scale = item.atom.math_scale
            right = max(right, item.atom.math.height_mm * scale - shift)
            left = max(left, item.atom.math.depth_mm * scale + shift)
    return right, left


def to_page(pts: np.ndarray) -> np.ndarray:
    """Column space -> page mm."""
    return np.column_stack((-pts[:, 1], pts[:, 0]))


def _to_column(pts: np.ndarray) -> np.ndarray:
    return np.column_stack((pts[:, 1], -pts[:, 0]))


def clamp_strokes(strokes: list[EmittedStroke], box: Box) -> list[EmittedStroke]:
    """Keep every point inside `box`; fields other than the points are carried over."""
    lo, hi = np.array(box[:2]), np.array(box[2:])
    return [replace(st, pts=np.clip(st.pts, lo, hi)) for st in strokes]


def _fit_groups(groups: list[list[np.ndarray]], lo: np.ndarray, hi: np.ndarray) -> list[list[np.ndarray]]:
    """Shift (and if necessary shrink) one atom so that its ink lies within `lo..hi`."""
    pts = [p for g in groups for p in g]
    if not pts:
        return groups
    merged = np.vstack(pts)
    p_lo, p_hi = merged.min(axis=0), merged.max(axis=0)
    scale = float(min(1.0, *((hi - lo) / np.maximum(p_hi - p_lo, 1e-6))))
    mid = 0.5 * (p_lo + p_hi)
    half = 0.5 * (p_hi - p_lo) * scale
    target = np.clip(mid, lo + half, hi - half)
    if scale >= 1.0 and np.allclose(target, mid):
        return groups
    return [[(p - mid) * scale + target for p in g] for g in groups]


def emit_column(
    column: Column,
    *,
    axis_x_mm: float,
    top_mm: float,
    length_mm: float,
    bounds: Box,
    style: ColumnStyle,
    align: str,
    perturb_cfg: PerturbConfig,
    scope_key: tuple[object, ...],
    block_id: str,
    selector: VariantSelector,
    page_index: int,
    missing_out: list[MissingGlyphBox],
    math_boxes_out: list[tuple[int | None, str, list[float]]],
    emphasis: EmphasisConfig,
) -> list[EmittedStroke]:
    """Draw one column centered on `axis_x_mm`; strokes follow reading order and stay within `bounds`."""
    items = column.items
    if not items:
        return []
    seed = perturb_cfg.seed
    line_rng = scope_rng(seed, "column", *scope_key)
    wave = LineWaveState.create(perturb_cfg, line_rng)
    still = replace(wave, amp_mm=0.0)
    wave_mult = neatness_factors(perturb_cfg.neatness)[0]

    slack = length_mm - column.natural_mm
    u, gap = top_mm, 0.0
    if align == "center":
        u += max(0.0, 0.5 * slack)
    elif align == "right":
        u += max(0.0, slack)
    elif align == "justify" and not column.is_last and len(items) > 1 and style.cell_mm is None:
        if 0.0 < slack < 0.35 * length_mm:
            gap = slack / (len(items) - 1)

    em, sx, sy = style.em_mm, style.scale_x, style.scale_y
    base_u = style.baseline_u
    lo = np.array([bounds[1], -bounds[2]])
    hi = np.array([bounds[3], -bounds[0]])
    context = _line_flat_chars(
        ShapedLine(atoms=[it.atom for it in items], natural_width_mm=0.0, ascent_mm=0.0, descent_mm=0.0)
    )
    strokes: list[EmittedStroke] = []
    pending: list[list[np.ndarray]] = []
    underlined = SpanCollector()
    dotted: list[float] = []
    seq = 0
    drift = 0.0

    def flush() -> None:
        merged = connect_inter_glyph_strokes(
            pending,
            font_size_mm=style.font_mm,
            neatness=perturb_cfg.neatness,
            rng=scope_rng(seed, "inter_glyph", *scope_key, seq),
        )
        strokes.extend(EmittedStroke(pts=to_page(p), kind="text", block_id=block_id) for p in merged)
        pending.clear()

    def report_missing(
        glyph: ResolvedGlyph, atom_idx: int, glyph_idx: int, y0: float, y1: float
    ) -> None:
        if not glyph.is_fallback or not glyph.char or glyph.char.isspace():
            return
        half = 0.5 * style.cross_mm
        y1 = min(max(y1, y0 + 2.0), bounds[3])
        missing_out.append(
            MissingGlyphBox(
                char=glyph.char[0],
                unicode_hex=f"U+{ord(glyph.char[0]):04X}",
                page_index=page_index,
                block_id=block_id,
                bbox_mm=[round(v, 2) for v in (axis_x_mm - half, y0, axis_x_mm + half, y1)],
                context=_build_missing_context(context, atom_idx, glyph_idx, glyph.char[0]),
                source="text",
                policy=selector.fallback_policy,
            )
        )

    def draw(
        glyph: ResolvedGlyph,
        rng: np.random.Generator,
        origin: float,
        baseline: float,
        scale_x: float,
        scale_y: float,
        italic: bool,
    ) -> list[np.ndarray]:
        return transform_glyph_strokes(
            glyph.strokes,
            origin_x_mm=origin,
            baseline_y_mm=baseline,
            font_size_mm=style.font_mm,
            units_per_em=style.units_per_em,
            baseline_u=base_u,
            advance_u=float(glyph.advance_u),
            cfg=perturb_cfg,
            rng=rng,
            line_state=still,
            extra_italic_deg=6.0 if italic else 0.0,
            char_scale_x=scale_x,
            char_scale_y=scale_y,
        )

    for idx, item in enumerate(items):
        atom = item.atom
        if item.mode == "space":
            flush()
            underlined.add(u, u + item.length_mm + gap, atom.underline)
            u += item.length_mm + gap
            continue
        if item.mode == "math" and atom.math is not None:
            flush()
            underlined.add(u, u, False)
            baseline_v = -axis_x_mm + _LATIN_MID_U * em * sx
            placed = translate_math_strokes(atom.math, u, baseline_v, scale=atom.math_scale)
            strokes.extend(
                EmittedStroke(pts=to_page(p), kind="formula", block_id=block_id)
                for p in (_fit_groups([placed], lo, hi)[0] if placed else [])
            )
            for ch, bb in translate_math_missing(atom.math, u, baseline_v, scale=atom.math_scale):
                missing_out.append(math_missing_box(ch, bb, atom.text, page_index, block_id, selector))
            math_boxes_out.append(
                (
                    atom.inline_index,
                    atom.text,
                    page_box(
                        u,
                        baseline_v - atom.math.height_mm * atom.math_scale,
                        u + item.length_mm,
                        baseline_v + atom.math.depth_mm * atom.math_scale,
                    ),
                )
            )
            u += item.length_mm + gap
            continue

        glyph_rng = scope_rng(seed, "glyph", *scope_key, seq)
        dx = wave.sample_dy(u, glyph_rng, mult=wave_mult)
        axis = axis_x_mm + dx
        groups: list[list[np.ndarray]] = []
        length = item.length_mm

        if item.mode == "rotated":
            pos, prev = u, ""
            for g_idx, g in enumerate(atom.glyphs):
                g_rng = scope_rng(seed, "glyph", *scope_key, seq)
                seq += 1
                pos += _kerning_mm(selector, prev, g.char, style)
                prev = g.char
                adv = _advance_mm(g, style)
                report_missing(g, idx, g_idx, pos, pos + adv)
                if atom.dots and takes_dot(g.char):
                    dotted.append(pos + 0.5 * adv)
                if g.strokes:
                    mid = _LATIN_MID_U
                    if g.char in _CORNER_BRACKETS:
                        mid = _EM_MID_U
                    elif g.char in _ROTATED_CJK:
                        ink = _ink(g)
                        mid = base_u - 0.5 * (ink[1] + ink[3]) if ink else _EM_MID_U
                    # Glyphs scale around their own middle, so place the middle rather than the edge.
                    inset = 0.5 * (adv - g.advance_u * em * sy) if style.cell_mm and g.char in _ROTATED_CJK else 0.0
                    origin = pos + inset + 0.5 * g.advance_u * em * (sy - 1.0)
                    groups.append(draw(g, g_rng, origin, -axis + mid * em * sx, sy, sx, atom.italic))
                pos += adv
        elif item.mode == "number":
            total = sum(g.advance_u for g in atom.glyphs) * em * sx
            fit = min(1.0, 0.96 * style.cross_mm / max(1e-6, total))
            x = axis - 0.5 * total * fit
            baseline = u + 0.5 * length + _LATIN_MID_U * em * sy
            for g_idx, g in enumerate(atom.glyphs):
                g_rng = scope_rng(seed, "glyph", *scope_key, seq)
                seq += 1
                report_missing(g, idx, g_idx, u, u + length)
                if g.strokes:
                    origin = x + 0.5 * g.advance_u * em * (sx * fit - 1.0)
                    placed = draw(g, g_rng, origin, baseline, sx * fit, sy, atom.italic)
                    groups.append([_to_column(p) for p in placed])
                x += g.advance_u * em * sx * fit
        else:
            g = atom.glyphs[0]
            seq += 1
            factor = sample_spacing_factor(perturb_cfg, glyph_rng, mult=0.35 if style.cell_mm else 1.0)
            jitter = item.length_mm * (factor - 1.0) - 0.25 * drift if length > 0.0 else 0.0
            report_missing(g, idx, 0, u, u + length)
            ink = _ink(g)
            if ink is not None:
                half_adv = 0.5 * g.advance_u
                if item.mode == "corner":
                    origin = axis + 0.42 * style.cross_mm - (half_adv + (ink[2] - half_adv) * sx) * em
                    baseline = u + 0.1 * style.font_mm * sy + (base_u - ink[1]) * em * sy
                elif item.mode == "center":
                    origin = axis - (half_adv + (0.5 * (ink[0] + ink[2]) - half_adv) * sx) * em
                    baseline = u + 0.5 * length + (base_u - 0.5 * (ink[1] + ink[3])) * em * sy
                else:
                    origin = axis - half_adv * em
                    inset = 0.5 * (length - style.font_mm * sy) if style.cell_mm else 0.0
                    baseline = u + inset + base_u * em * sy
                placed = draw(g, glyph_rng, origin, baseline, sx, sy, atom.italic)
                groups.append([_to_column(p) for p in placed])
            drift += jitter
            length += jitter

        if atom.dots and item.mode != "rotated" and takes_dot(atom.text):
            dotted.append(u + 0.5 * length)
        underlined.add(u, u + length, atom.underline)
        if atom.bold and emphasis.bold:
            groups = [retrace(g, emphasis) for g in groups]

        # Only neighbouring upright characters, or letters of one word, may be joined by ligatures.
        if item.mode != "upright":
            flush()
        pending.extend(_fit_groups(groups, lo, hi))
        if item.mode != "upright" or not groups:
            flush()
        u += length + gap

    flush()
    # In vertical text the line runs left of the characters and the dots stand right of them.
    mark_rng = scope_rng(seed, "marks", *scope_key)
    beside = 0.58 * style.cross_mm
    line_x = max(axis_x_mm - beside, bounds[0] + 0.3)
    dot_x = min(axis_x_mm + beside, bounds[2] - 0.4)
    marks: list[np.ndarray] = []
    if emphasis.underline:
        marks += underline_strokes(underlined.spans, -line_x, mark_rng)
    if emphasis.dots:
        marks += [dot_stroke(d, -dot_x, style.font_mm, mark_rng) for d in dotted]
    strokes.extend(EmittedStroke(pts=to_page(p), kind="text", block_id=block_id) for p in marks)
    return clamp_strokes(strokes, bounds)


def page_box(u0: float, v0: float, u1: float, v1: float) -> list[float]:
    """Column-space rectangle -> page `[x0, y0, x1, y1]`."""
    return [round(-v1, 2), round(u0, 2), round(-v0, 2), round(u1, 2)]


def math_missing_box(
    ch: str, bb: list[float], latex: str, page_index: int, block_id: str, selector: VariantSelector
) -> MissingGlyphBox:
    """Missing character of a rotated formula; `bb` is in column space."""
    return MissingGlyphBox(
        char=ch[0],
        unicode_hex=f"U+{ord(ch[0]):04X}",
        page_index=page_index,
        block_id=block_id,
        bbox_mm=page_box(*bb),
        context=f"${latex[:36]}$",
        source="formula",
        policy=selector.fallback_policy,
    )


def column_rule_segments(area: Box, style: str, pitch_mm: float, cell_mm: float | None) -> list[Box]:
    """Rules of vertical paper, counted from the right edge like the columns.

    Mirrored by `verticalRuleSegments` in `frontend/src/canvas/verticalRules.ts`.
    """
    x0, y0, x1, y1 = area
    pitch = max(2.0, float(pitch_mm))
    if style == "none" or x1 - x0 < pitch - 0.05:
        return []
    cols = int((x1 - x0 + 0.05) / pitch)
    left, bottom = max(x0, x1 - cols * pitch), y1
    rows = [y0, y1]
    if style == "grid":
        cell = max(2.0, float(cell_mm or pitch))
        count = int((y1 - y0 + 0.05) / cell)
        rows = [min(y1, y0 + k * cell) for k in range(count + 1)]
        bottom = rows[-1]
    segments = [(max(x0, x1 - k * pitch), y0, max(x0, x1 - k * pitch), bottom) for k in range(cols + 1)]
    segments += [(x1, y, left, y) for y in rows]
    return segments


def column_rule_strokes(
    area: Box, ruled: RuledConfig, *, pitch_mm: float, cell_mm: float | None, rng: np.random.Generator
) -> list[EmittedStroke]:
    """Hand-drawn rules, for users who want the machine to draw them."""
    strokes = [
        EmittedStroke(
            pts=hand_draw_polyline(
                np.array([[ax, ay], [bx, by]], dtype=np.float64), 0.14, rng, overshoot_mm=0.0, resample_step_mm=2.5
            ),
            kind="rule",
            block_id="page-rule",
            reversible=True,
        )
        for ax, ay, bx, by in column_rule_segments(area, ruled.style, pitch_mm, cell_mm)
    ]
    return clamp_strokes(strokes, area)
