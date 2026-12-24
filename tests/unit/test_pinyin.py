"""Pinyin above the characters."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pytest

from hwfont_sdk.reader import HwFontReader
from inkcraft.api.schemas import LayoutConfig, PerturbConfig, PinyinConfig, TextConfig
from inkcraft.docparse.docir import MathInline, TextInline
from inkcraft.docparse.service import parse_plain_text
from inkcraft.layout.composer import ComposedPage, compose_document
from inkcraft.layout.pinyin import annotate, candidates, is_polyphonic, normalize_reading, with_reading

ROOT = Path(__file__).resolve().parents[2]
STILL = PerturbConfig(
    neatness=1.0, scale_jitter=0, slant_deg=0, baseline_wave_amp_mm=0, spacing_jitter=0, rotation_jitter_deg=0
)


def _t(text: str, **extra: Any) -> TextInline:
    return TextInline(text=text, **extra)


@pytest.mark.parametrize(
    ("raw", "reading"),
    [
        ("háng", "háng"), ("hang2", "háng"), ("HANG2", "háng"), ("lv4", "lǜ"), ("nu:3", "nǚ"), ("lüe4", "lüè"),
        ("ma5", "ma"), ("de", "de"), ("x9", None), ("行", None), ("", None), ("a b", None),
    ],
)  # fmt: skip
def test_typed_readings(raw: str, reading: str | None) -> None:
    assert normalize_reading(raw) == reading


def test_words_decide_the_reading_even_across_styles() -> None:
    inlines = [_t("银"), _t("行", bold=True), _t("，行走 ab"), MathInline(latex="x"), _t("长大")]
    readings = annotate(inlines)
    assert (readings[1, 0], readings[2, 1], readings[4, 0]) == ("háng", "xíng", "zhǎng")
    assert not {(2, 0), (2, 3), (2, 4), (2, 5)} & readings.keys()
    assert {"xíng", "háng"} <= set(candidates("行")) and candidates("a") == ()


def test_words_worth_checking_and_plain_tones() -> None:
    assert all(is_polyphonic(c) for c in "行长重乐") and not any(is_polyphonic(c) for c in "一不年写a")
    assert list(annotate([_t("一定不是")]).values())[::2] == ["yī", "bù"]


def test_a_fixed_reading_splits_the_text_and_goes_away_again() -> None:
    inlines = [_t("人行道", bold=True)]
    fixed = with_reading(inlines, (0, 1), "háng")
    assert fixed == [_t("人", bold=True), _t("行", bold=True, pinyin="háng"), _t("道", bold=True)]
    assert annotate(fixed)[1, 0] == "háng"
    assert annotate(fixed, only_fixed=True) == {(1, 0): "háng"}
    assert with_reading(fixed, (1, 0), None) == inlines


def test_a_reading_for_several_characters_is_shared_out() -> None:
    assert annotate([_t("银行", pinyin="yin2 hang2")]) == {(0, 0): "yín", (0, 1): "háng"}
    assert annotate([_t("哪儿", pinyin="nǎr")]) == {(0, 0): "nǎr"}
    one = with_reading([_t("银行", pinyin="yín háng")], (0, 1), "xíng")
    assert one == [_t("银", pinyin="yín"), _t("行", pinyin="xíng")]


def _compose(md: str, pinyin: dict[str, Any] | None = None, **text: Any) -> list[ComposedPage]:
    config = LayoutConfig(
        perturb=STILL,
        pinyin=PinyinConfig(**(pinyin or {})),
        text=TextConfig(**{"first_line_indent_chars": 0, "align": "left", "font_size_mm": 8, **text}),
    )
    with HwFontReader(ROOT / "fonts" / "lin_kaishu.hwfont") as reader:
        return compose_document(parse_plain_text("", md, "d"), reader, config)


def _pts(page: ComposedPage, kind: str = "text") -> np.ndarray:
    return np.vstack([np.array(s.pts).reshape(-1, 2) for s in page.strokes if s.kind == kind])


def _count(page: ComposedPage, kind: str = "text") -> int:
    return sum(s.kind == kind for s in page.strokes)


def test_off_and_marked_without_marks_write_nothing_extra() -> None:
    plain = _compose("山水一日")[0]
    assert [s.pts for s in _compose("山水一日", {"mode": "marked"})[0].strokes] == [s.pts for s in plain.strokes]
    ruby = "山<ruby>水<rt>shuǐ</rt></ruby>一日"
    assert _count(_compose(ruby)[0]) == _count(plain)
    marked = _count(_compose(ruby, {"mode": "marked"})[0])
    assert _count(plain) < marked < _count(_compose(ruby, {"mode": "all"})[0])


def test_pinyin_is_above_its_line_and_inside_the_margins() -> None:
    page = _compose("山水一日", {"mode": "all", "grid": True})[0]
    grid = _pts(page, "rule")
    assert _count(page, "rule") == 4
    assert np.ptp(grid[:, 1]) == pytest.approx(0.6 * 8, abs=0.5)
    assert _pts(page)[:, 1].min() >= 22 and grid[:, 1].min() >= 22 - 0.3
    hanzi = _pts(_compose("山水一日")[0])
    lowest = _pts(page)[:, 1].max()
    assert lowest > grid[:, 1].max() + 0.8 * np.ptp(hanzi[:, 1])  # the characters are below the grid


def test_long_syllables_widen_narrow_columns_without_overlapping() -> None:
    page = _compose("山山山山", {"mode": "all", "size_ratio": 1.0})[0]
    plain = _compose("山山山山")[0]
    assert np.ptp(_pts(page)[:, 0]) > 1.3 * np.ptp(_pts(plain)[:, 0])


def test_lines_per_page_still_hold_with_pinyin() -> None:
    area = {"lines_per_page": 10, "auto_font_size": True, "align": "justify"}
    text = "  \n".join(["山水一日"] * 10)
    pages = _compose(text, {"mode": "all"}, **area)
    assert len(pages) == 1
    assert _pts(pages[0])[:, 1].max() <= pages[0].height_mm - 22 + 0.1


def test_vertical_text_and_tables_have_no_pinyin() -> None:
    on = {"mode": "all", "grid": True}
    vertical = _compose("山水", on, writing_direction="vertical")[0]
    assert _count(vertical) == _count(_compose("山水", writing_direction="vertical")[0])
    table = "| 山 | 水 |\n| --- | --- |\n| 三 | 人 |"
    assert len(_compose(table, on)[0].strokes) == len(_compose(table)[0].strokes)
