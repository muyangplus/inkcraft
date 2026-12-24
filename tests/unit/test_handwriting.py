"""Characters written on a tablet: taken as written, in the order they were written."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from hwbuilder.handwriting import PAD_BOX, place, problem_with, read_handwriting, write_font
from hwbuilder.priors import load_builtin_priors
from hwfont_sdk import HwFontMeta, HwFontReader
from supplement_helpers import HANZI, dump, lean, make_written_font

PRIORS = load_builtin_priors()


def _write(chars: str, seed: int = 3, repeats: int = 1) -> dict[str, list[list[np.ndarray]]]:
    rng = np.random.default_rng(seed)
    return {ch: [lean(PRIORS[ch], rng) for _ in range(repeats)] for ch in chars}


def _span(strokes: list[np.ndarray]) -> float:
    return float(np.ptp(np.vstack(strokes), axis=0).max())


def test_stroke_order_and_direction_are_kept_even_if_unusual(tmp_path: Path) -> None:
    usual = _write("永")["永"][0]
    mine = [s[::-1] for s in usual[::-1]]
    result = read_handwriting({"永": [mine]})
    kept = result.char_variants["永"][0]
    assert kept.source == "scan" and len(kept.strokes) == len(mine)
    for got, wrote in zip(kept.strokes, mine):
        np.testing.assert_allclose(got[0], wrote[0], atol=1)
        np.testing.assert_allclose(got[-1], wrote[-1], atol=1)


def test_joined_up_writing_is_not_an_error() -> None:
    joined = [np.vstack(PRIORS["永"])]
    assert problem_with("永", joined) is None
    assert read_handwriting({"永": [joined]}).reports[0].status == "added"


def test_every_repeat_is_used_and_the_rest_is_filled_up() -> None:
    result = read_handwriting(_write("永学", repeats=2))
    for variants in result.char_variants.values():
        assert [v.source for v in variants][:1] == ["scan"]
        assert len(variants) == 4


def test_small_writing_is_enlarged_evenly() -> None:
    small = {ch: [[s * 0.5 + 250 for s in v] for v in vs] for ch, vs in _write(HANZI[:20]).items()}
    placed = place(small)
    ratios = [_span(placed[ch][0]) / _span(small[ch][0]) for ch in small]
    assert np.ptp(ratios) < 0.25  # the few that would stick out are held back
    assert np.median([_span(v[0]) for v in placed.values()]) == pytest.approx(PAD_BOX[2] - PAD_BOX[0], rel=0.05)
    pts = np.vstack([s for v in placed.values() for s in v[0]])
    assert pts.min() >= 0 and pts.max() <= 1000


def test_punctuation_keeps_its_size_and_height() -> None:
    comma = np.array([[480.0, 760.0], [500.0, 800.0], [470.0, 860.0]])
    got = place({"，": [[comma]]})["，"][0][0]
    np.testing.assert_allclose(got[:, 1], comma[:, 1])
    assert got[:, 0].min() == 100


def test_adding_to_a_font_follows_its_size_and_leaves_the_rest_alone(tmp_path: Path) -> None:
    font = make_written_font(tmp_path / "f.hwfont", HANZI[:30])
    before = dump(font)
    result = read_handwriting(_write(HANZI[:2] + HANZI[30:45]), font)
    assert [r.status for r in result.reports] == ["exists"] * 2 + ["added"] * 15
    assert all(len(v) == 2 for v in result.char_variants.values())  # as many as the font has
    with HwFontReader(font) as reader:
        old = np.median([_span([s.pts for s in reader.variants(ch)[0].strokes]) for ch in HANZI[:30]])
    new = np.median([_span(v[0].strokes) for v in result.char_variants.values()])
    assert new == pytest.approx(old, rel=0.08)
    assert dump(font) == before


def test_a_dot_too_small_to_write_is_reported() -> None:
    speck = [np.array([[500.0, 500.0], [504.0, 500.0]])]
    assert "太小" in (problem_with("永", speck) or "")
    report = read_handwriting({"永": [speck]}).reports[0]
    assert (report.status, report.detail) == ("qc_failed", "写得太小，请重写")


def test_new_font_is_complete_and_valid(tmp_path: Path) -> None:
    result = read_handwriting({**_write("永和"), "，": [[np.array([[480.0, 760.0], [470.0, 860.0]])]]})
    path = write_font(tmp_path / "new.hwfont", HwFontMeta(writer_name="我"), result.char_variants)
    with HwFontReader(path) as reader:
        assert reader.verify().ok
        assert reader.charset() == {"永", "和", "，"}
        assert reader.variants("永")[0].advance == 1000
        assert reader.variants("，")[0].advance == 280
