"""Pinyin above Chinese characters: readings, and syllables written with the writer's own letters.

Fonts have no letters with tone marks, so `ǎ` is an `a` with a mark drawn above it.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, replace
from functools import lru_cache
import re
import unicodedata

import numpy as np

from inkcraft.api.schemas import PerturbConfig, PinyinConfig
from inkcraft.docparse.docir import DocInline, TextInline
from inkcraft.docparse.inline_format import merge_text
from inkcraft.layout.perturb import hand_draw_polyline, transform_glyph_strokes
from inkcraft.writers.selector import MixedVariantSelector, ResolvedGlyph, VariantSelector

Selector = VariantSelector | MixedVariantSelector
CharPos = tuple[int, int]  # inline index, character index

# Free space around the pinyin, relative to the character size.
_GAP = 0.06
_BELOW = 0.04
_MIN_SQUEEZE = 0.75  # narrower syllables make the character cell wider instead
_LETTER_GAP_U = 25.0

# Marks around (0, 0) = middle of the bottom edge, in units of the x-height; y points down.
_TONES: dict[str, list[tuple[float, float]]] = {
    "\u0304": [(-0.32, -0.16), (0.32, -0.18)],
    "\u0301": [(-0.18, 0.0), (0.2, -0.38)],
    "\u030c": [(-0.28, -0.34), (0.0, 0.0), (0.28, -0.36)],
    "\u0300": [(-0.2, -0.38), (0.18, 0.0)],
}
_DIAERESIS = [[(-0.24, -0.14), (-0.2, 0.0)], [(0.2, -0.14), (0.24, 0.0)]]
_CIRCUMFLEX = [[(-0.22, 0.0), (0.0, -0.18), (0.22, 0.0)]]


# -- readings -------------------------------------------------------------------------------------


_PLAIN_TONE = {"一": {"yí": "yī", "yì": "yī"}, "不": {"bú": "bù"}}


def _read(text: str) -> list[str]:
    """One reading per character, chosen by the words around it; empty for anything but hanzi."""
    from pypinyin import Style, pinyin  # loads its dictionaries, so only when needed

    found = pinyin(text, style=Style.TONE, errors=lambda other: [""] * len(other))
    out = [item[0] or "" for item in found]
    if len(out) == len(text):  # some words have the spoken tone (yí dìng); dictionaries write the plain one
        out = [_PLAIN_TONE.get(ch, {}).get(s, s) for ch, s in zip(text, out)]
    return out if len(out) == len(text) else [_read_one(ch) for ch in text]


def _read_one(ch: str) -> str:
    options = candidates(ch)
    return options[0] if options else ""


@lru_cache(maxsize=4096)
def candidates(ch: str) -> tuple[str, ...]:
    """All readings of one character, the most common first; empty for anything but hanzi."""
    from pypinyin import Style, pinyin

    found = pinyin(ch, style=Style.TONE, heteronym=True, errors="ignore")
    return tuple(dict.fromkeys(found[0])) if found else ()


@lru_cache(maxsize=1)
def _usual_readings() -> dict[str, tuple[str, ...]]:
    """Readings found in at least two of the known words, the most frequent first."""
    from pypinyin.phrases_dict import phrases_dict

    counts: dict[str, Counter[str]] = defaultdict(Counter)
    for word, syllables in phrases_dict.items():
        if len(word) == len(syllables):
            for ch, options in zip(word, syllables):
                counts[ch][_PLAIN_TONE.get(ch, {}).get(options[0], options[0])] += 1
    return {ch: tuple(s for s, n in c.most_common() if n >= 2) for ch, c in counts.items()}


def is_polyphonic(ch: str) -> bool:
    """Whether the reading is worth checking: rare and archaic readings do not count."""
    return len(_usual_readings().get(ch, ())) > 1


_SYLLABLE_RE = re.compile(r"[a-zü]{1,7}")


def normalize_reading(raw: str) -> str | None:
    """A syllable with its tone mark from what people type (`háng`, `hang2`, `lv4`), or None."""
    from pypinyin.contrib.tone_convert import to_tone

    text = unicodedata.normalize("NFC", raw.strip().lower().replace("ɡ", "g").replace("u:", "ü"))
    text = text.replace("v", "ü")
    if text[-1:] in {"0", "5"}:  # neutral tone
        text = text[:-1]
    if text[-1:] in {"1", "2", "3", "4"}:
        text = unicodedata.normalize("NFC", to_tone(text))
    letters = "".join(c for c in unicodedata.normalize("NFD", text) if c not in _TONES)
    return text if _SYLLABLE_RE.fullmatch(unicodedata.normalize("NFC", letters)) else None


def with_reading(inlines: Sequence[DocInline], pos: CharPos, reading: str | None) -> list[DocInline]:
    """Copy of `inlines` in which one character has a fixed reading, or an automatic one again."""
    idx, char_idx = pos
    target = inlines[idx]
    assert isinstance(target, TextInline)
    fixed = _fixed_readings(target.text, target.pinyin) if target.pinyin else {}
    fixed.pop(char_idx, None)
    if reading:
        fixed[char_idx] = reading
    pieces: list[DocInline] = [
        target.model_copy(update={"text": ch, "pinyin": fixed.get(i)}) for i, ch in enumerate(target.text)
    ]
    return merge_text([*inlines[:idx], *pieces, *inlines[idx + 1 :]])


def _fixed_readings(text: str, fixed: str) -> dict[int, str]:
    """Spread the syllables of a manual reading over the characters, one each.

    Fewer syllables than characters (哪儿 nǎr) leave the last characters without pinyin.
    """
    spots = [i for i, ch in enumerate(text) if not ch.isspace()]
    syllables = [normalize_reading(s) or s for s in fixed.split()]
    if not spots:
        return {}
    if len(syllables) > len(spots):
        syllables = [*syllables[: len(spots) - 1], "".join(syllables[len(spots) - 1 :])]
    return dict(zip(spots, syllables))


def annotate(inlines: Sequence[DocInline], *, only_fixed: bool = False) -> dict[CharPos, str]:
    """Pinyin of every character, keyed by its position. Manual readings win."""
    out: dict[CharPos, str] = {}
    run: list[tuple[int, str]] = []

    def flush() -> None:
        if run and not only_fixed:
            readings = iter(_read("".join(text for _, text in run)))
            for idx, text in run:
                for pos in range(len(text)):
                    syllable = next(readings)
                    if syllable:
                        out[idx, pos] = syllable
        run.clear()

    for idx, inl in enumerate(inlines):
        if isinstance(inl, TextInline):
            run.append((idx, inl.text))
        else:
            flush()
    flush()
    for idx, inl in enumerate(inlines):
        if isinstance(inl, TextInline) and inl.pinyin:
            for pos in range(len(inl.text)):
                out.pop((idx, pos), None)
            out.update({(idx, pos): s for pos, s in _fixed_readings(inl.text, inl.pinyin).items()})
    return out


# -- syllables ------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class PinyinStyle:
    """Measures of the pinyin of one block. The band has three equal zones, like four-line paper."""

    band_mm: float
    gap_mm: float  # between the band and the characters
    line_mm: float  # smallest height of a line with pinyin
    grid: bool

    @classmethod
    def create(cls, config: PinyinConfig, font_mm: float, scale_y: float) -> PinyinStyle:
        size = font_mm * scale_y
        return cls(config.size_ratio * size, _GAP * size, pinyin_line_ratio(config) * size, config.grid)


def pinyin_line_ratio(config: PinyinConfig) -> float:
    """Height of a line with pinyin relative to the character size."""
    return 1.0 + config.size_ratio + _GAP + _BELOW


@dataclass(frozen=True, slots=True)
class Syllable:
    text: str
    glyphs: tuple[ResolvedGlyph, ...]
    font_mm: float
    width_mm: float
    units_per_em: float
    baseline_u: float
    style: PinyinStyle

    @property
    def min_width_mm(self) -> float:
        """Width to reserve, including the space to the next syllable."""
        return self.width_mm * _MIN_SQUEEZE + 0.12 * self.font_mm


class PinyinSetter:
    """Turns the readings of one block into syllables ready to be placed."""

    def __init__(
        self,
        inlines: Sequence[DocInline],
        config: PinyinConfig,
        selector: Selector,
        *,
        font_mm: float,
        scale_y: float,
        units_per_em: float,
        baseline_u: float,
    ) -> None:
        self._readings = annotate(inlines, only_fixed=config.mode == "marked")
        self._selector = selector
        self._upm = max(1.0, units_per_em)
        self._base = baseline_u
        self._style = PinyinStyle.create(config, font_mm, scale_y)
        self._x_height = _x_height(selector, baseline_u) if self._readings else 0.0

    def syllable(self, inline_idx: int, char_idx: int, rng: np.random.Generator) -> Syllable | None:
        text = self._readings.get((inline_idx, char_idx))
        if not text:
            return None
        glyphs = [
            g for letter in _letters(text) if (g := _accented(letter, self._selector, rng, self._base, self._x_height))
        ]
        if not glyphs:
            return None
        font = self._style.band_mm / 3.0 / self._x_height * self._upm
        width_u = sum(g.advance_u for g in glyphs) + _LETTER_GAP_U * (len(glyphs) - 1)
        return Syllable(
            text, tuple(glyphs), font, width_u / self._upm * font, self._upm, self._base, self._style
        )


def _x_height(selector: Selector, baseline_u: float) -> float:
    """Height of this writer's small letters, so that they fill the middle zone."""
    probe, rng = selector.clone(), np.random.default_rng(0)
    heights = []
    for ch in "aceimnorsuvxz":
        glyph = probe.select(ch, rng) if probe.has(ch) else None
        if glyph is not None and glyph.strokes and ch != "i":
            heights.append(baseline_u - float(np.vstack(glyph.strokes)[:, 1].min()))
    return float(np.clip(np.median(heights), 250.0, 650.0)) if heights else 440.0


def _letters(syllable: str) -> list[tuple[str, str]]:
    """Base letters with their combining marks."""
    out: list[tuple[str, str]] = []
    for ch in unicodedata.normalize("NFD", syllable.replace("ɡ", "g")):
        if unicodedata.combining(ch) and out:
            out[-1] = (out[-1][0], out[-1][1] + ch)
        elif not ch.isspace():
            out.append((ch, ""))
    return out


def _accented(
    letter: tuple[str, str], selector: Selector, rng: np.random.Generator, baseline_u: float, x_height: float
) -> ResolvedGlyph | None:
    base, marks = letter
    glyph = selector.select(base, rng)
    if glyph is None or not glyph.strokes or not marks:
        return glyph
    strokes = list(glyph.strokes)
    if base in "ij":  # the tone mark takes the place of the dot
        body = [s for s in strokes if s[:, 1].max() > baseline_u - 0.95 * x_height]
        strokes = body or strokes
    ink = np.vstack(strokes)
    x = 0.5 * float(ink[:, 0].min() + ink[:, 0].max())
    y = min(float(ink[:, 1].min()), baseline_u - x_height) - 0.16 * x_height
    for shapes, mark, height in ((_DIAERESIS, "\u0308", 0.26), (_CIRCUMFLEX, "\u0302", 0.28)):
        if mark in marks:
            strokes += [np.array(s) * x_height + (x, y) for s in shapes]
            y -= height * x_height
    for mark in marks:
        if mark in _TONES:
            strokes.append(np.array(_TONES[mark]) * x_height + (x, y))
    return replace(glyph, strokes=strokes)


def draw_syllable(
    syllable: Syllable, *, center_x: float, max_width_mm: float, text_top_mm: float, cfg: PerturbConfig,
    rng: np.random.Generator,
) -> tuple[list[np.ndarray], list[tuple[str, list[float]]]]:
    """Strokes of a syllable above `text_top_mm`, and the letters the font lacks with their boxes."""
    s = syllable
    top = text_top_mm - s.style.gap_mm - s.style.band_mm
    baseline = top + s.style.band_mm * 2.0 / 3.0
    squeeze = min(1.0, max_width_mm / max(1e-6, s.width_mm))
    mm = s.font_mm / s.units_per_em * squeeze
    x = center_x - 0.5 * s.width_mm * squeeze
    strokes: list[np.ndarray] = []
    missing: list[tuple[str, list[float]]] = []
    for glyph in s.glyphs:
        width = glyph.advance_u * mm
        if glyph.is_fallback:
            missing.append((glyph.char, [x, top, x + max(width, 0.5), top + s.style.band_mm]))
        if glyph.strokes:
            strokes += transform_glyph_strokes(
                glyph.strokes,
                # Scaling is anchored at the middle of the glyph.
                origin_x_mm=x + 0.5 * width - 0.5 * glyph.advance_u * s.font_mm / s.units_per_em,
                baseline_y_mm=baseline,
                font_size_mm=s.font_mm,
                units_per_em=s.units_per_em,
                baseline_u=s.baseline_u,
                advance_u=float(glyph.advance_u),
                cfg=cfg,
                rng=rng,
                scale_mult=0.4,
                slant_mult=0.4,
                rot_mult=0.4,
                allow_cursive=False,
                char_scale_x=squeeze,
            )
        x += width + _LETTER_GAP_U * mm
    return strokes, missing


def grid_strokes(
    style: PinyinStyle, *, x0_mm: float, x1_mm: float, text_top_mm: float, rng: np.random.Generator
) -> list[np.ndarray]:
    """The four lines (四线三格) across the whole line of text."""
    top = text_top_mm - style.gap_mm - style.band_mm
    return [
        hand_draw_polyline(
            np.array([[x0_mm, y], [x1_mm, y]], dtype=np.float64), 0.06, rng, overshoot_mm=0.0, resample_step_mm=3.0
        )
        for y in (top + k * style.band_mm / 3.0 for k in range(4))
    ]
