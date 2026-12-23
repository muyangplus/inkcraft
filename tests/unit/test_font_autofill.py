"""Generating missing characters from the handwriting a font already has."""

from __future__ import annotations

from pathlib import Path
import sqlite3

import numpy as np
import pytest

from hwbuilder.autofill import fill_missing
from hwbuilder.priors import load_builtin_priors
from hwbuilder.qc_export import VariantCandidate, chamfer_distance
from hwbuilder.supplement import merge_glyphs, read_supplement_scans
from hwfont_sdk import USER_VERSION, HwFontMeta, HwFontReader, HwFontWriter
from supplement_helpers import HANZI, LINE, dump, lean, make_sheet, make_written_font, scan

KNOWN, NEW = HANZI[:45], HANZI[45:]


@pytest.fixture(scope="module")
def font(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return make_written_font(tmp_path_factory.mktemp("font") / "a.hwfont", KNOWN)


def _points(strokes: list) -> np.ndarray:
    return np.vstack([np.asarray(s, dtype=float) for s in strokes])


def test_new_characters_follow_the_handwriting(font: Path) -> None:
    raw = font.read_bytes()
    res = fill_missing(font, [*NEW, "永"])
    assert font.read_bytes() == raw
    assert res.training.basis == "handwriting" and res.training.learned
    assert res.training.usable_chars >= 40
    assert res.training.report.model_error_u < res.training.report.template_error_u
    status = {r.char: r.status for r in res.reports}
    assert status["永"] == "exists" and {status[ch] for ch in NEW} == {"generated"}
    templates = load_builtin_priors()
    closer = [
        chamfer_distance(res.char_variants[ch][0].strokes, lean(templates[ch]))
        < chamfer_distance(templates[ch], lean(templates[ch]))
        for ch in NEW
    ]
    assert np.mean(closer) > 0.8
    for variants in res.char_variants.values():
        assert len(variants) == 2 and all(v.source == "generated" for v in variants)
    # Same size as the hanzi the font has: this writer's are squat, and 口 is smaller than 果
    got, want = ([np.ptp(_points(s), axis=0).max() for s in side] for side in zip(
        *((res.char_variants[ch][0].strokes, lean(templates[ch])) for ch in NEW)
    ))  # fmt: skip
    assert np.median(np.abs(np.array(got) - np.array(want))) < 90


def test_too_little_handwriting_is_reported(tmp_path: Path) -> None:
    res = fill_missing(make_written_font(tmp_path / "a.hwfont", HANZI[10:25]), ["年"])
    assert res.training.basis == "none" and not res.training.learned
    assert 0 < res.training.usable_chars < res.training.minimum == 20
    # Standard strokes with natural variation are still offered, for the user to decide
    assert [r.status for r in res.reports] == ["generated"]


def test_learning_nothing_is_reported(tmp_path: Path) -> None:
    writer = HwFontWriter(tmp_path / "std.hwfont", HwFontMeta(writer_name="标准"))
    for ch in KNOWN:
        writer.add_variant(ch, load_builtin_priors()[ch], source="scan")
    res = fill_missing(writer.finalize(), ["行"])
    assert res.training.basis == "handwriting" and not res.training.learned
    assert res.training.report.model_error_u >= res.training.report.template_error_u


def test_handwriting_is_preferred_and_its_absence_reported(tmp_path: Path) -> None:
    font = make_written_font(tmp_path / "gen.hwfont", KNOWN, source="generated")
    assert fill_missing(font, ["行"]).training.basis == "font"

    mixed = HwFontWriter(tmp_path / "mixed.hwfont", HwFontMeta(writer_name="混"))
    templates = load_builtin_priors()
    for i, ch in enumerate(KNOWN):
        mixed.add_variant(ch, lean(templates[ch]), source="scan" if i < 25 else "generated")
    training = fill_missing(mixed.finalize(), ["行"]).training
    assert training.basis == "handwriting" and training.usable_chars <= 25


def test_characters_without_a_template_are_listed(font: Path) -> None:
    res = fill_missing(font, ["龘", "，", "A", "7", "行"])
    assert {r.char: r.status for r in res.reports} == {
        "龘": "no_template", "，": "not_hanzi", "A": "not_hanzi", "7": "not_hanzi", "行": "generated",
    }  # fmt: skip
    assert set(res.char_variants) == {"行"}


def test_unreadable_characters_are_left_out(font: Path) -> None:
    res = fill_missing(font, ["正", "果"], ocr_fn=lambda _img: [("正", 1.0)])
    assert {r.char: r.status for r in res.reports} == {"正": "generated", "果": "ocr_failed"}


def test_marks_survive_and_are_not_training_data(font: Path, tmp_path: Path) -> None:
    before = dump(font)
    res = fill_missing(font, list(NEW))
    filled = tmp_path / "filled.hwfont"
    merge_glyphs(font, filled, res.char_variants, auto_generated=True)
    for table, rows in before.items():
        assert [r for r in dump(filled)[table] if r in rows] == rows
    copied = tmp_path / "exported.hwfont"
    copied.write_bytes(filled.read_bytes())
    with HwFontReader(copied) as reader:
        assert reader.verify().ok and reader.auto_generated() == set(NEW)
        # "generated" variants of a handwritten character do not make it a generated one
        assert [v.source for v in reader.variants("永")] == ["scan", "generated"]
    conn = sqlite3.connect(copied)
    assert conn.execute("PRAGMA user_version").fetchone()[0] == USER_VERSION == 1
    conn.close()
    with HwFontReader(font) as old:
        assert old.auto_generated() == frozenset()

    again = fill_missing(filled, ["龘"]).training
    assert again.usable_chars == res.training.usable_chars


def test_handwriting_replaces_generated_characters_only(font: Path, tmp_path: Path) -> None:
    filled, out = tmp_path / "filled.hwfont", tmp_path / "out.hwfont"
    merge_glyphs(font, filled, fill_missing(font, ["正", "果"]).char_variants, auto_generated=True)
    by_hand = [VariantCandidate(LINE, source="scan")]
    merge_glyphs(filled, out, {"正": by_hand})
    with HwFontReader(out) as reader:
        assert [v.source for v in reader.variants("正")] == ["scan"]
        assert reader.auto_generated() == {"果"} and reader.verify().ok
    old, new = dump(filled), dump(out)
    gone = {r[0] for r in old["variants"]} - {r[0] for r in new["variants"]}
    assert len(old["variants"]) - len(new["variants"]) == 1 and len(gone) <= 2
    with pytest.raises(ValueError, match="不能覆盖"):
        merge_glyphs(out, tmp_path / "x", {"正": by_hand})
    with pytest.raises(ValueError, match="不能覆盖"):
        merge_glyphs(filled, tmp_path / "x", {"果": by_hand}, auto_generated=True)


def test_hand_adjusted_variants_survive_a_replacement(font: Path, tmp_path: Path) -> None:
    filled = tmp_path / "filled.hwfont"
    merge_glyphs(font, filled, fill_missing(font, ["正"]).char_variants, auto_generated=True)
    conn = sqlite3.connect(filled)
    conn.execute("UPDATE variants SET source = 'manual' WHERE variant_no = 1 AND glyph_id = "
                 "(SELECT glyph_id FROM glyphs WHERE char = '正')")  # fmt: skip
    conn.commit()
    conn.close()
    out = tmp_path / "out.hwfont"
    merge_glyphs(filled, out, {"正": [VariantCandidate(LINE, source="scan")]})
    with HwFontReader(filled) as old, HwFontReader(out) as new:
        assert [v.source for v in new.variants("正")] == ["manual", "scan"]
        kept, was = new.variants("正")[0], old.variants("正")[1]
        assert all(np.array_equal(a.pts, b.pts) for a, b in zip(kept.strokes, was.strokes, strict=True))
        assert new.auto_generated() == frozenset() and new.verify().ok


def test_a_scan_may_replace_a_generated_character(font: Path, tmp_path: Path) -> None:
    filled = tmp_path / "filled.hwfont"
    merge_glyphs(font, filled, fill_missing(font, ["正"]).char_variants, auto_generated=True)
    manifest, pdf = make_sheet(tmp_path, "正永")
    res = read_supplement_scans(filled, manifest, [(0, scan(manifest, pdf, tmp_path / "scans")[0])])
    assert {r.char: (r.status, r.replaced) for r in res.reports} == {
        "正": ("added", True), "永": ("exists", False),
    }  # fmt: skip
