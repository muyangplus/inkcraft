"""Editing single variants in a font file, and undoing it."""

from __future__ import annotations

from pathlib import Path
import shutil

import numpy as np
import pytest

from hwfont_sdk import HwFontReader
from hwfont_sdk.edits import (
    carry_edits,
    check_strokes,
    edit_variant,
    edited_variants,
    lost_edits,
    restore_variant,
    unedited_sha256,
)
from supplement_helpers import dump, make_font

NEW = [np.array([[10, 20], [990, 30]]), np.array([[500, 0], [500, 1000]])]
OTHER = [np.array([[1, 2], [3, 4], [5, 6]])]


def _ids(font: Path, ch: str) -> list[int]:
    with HwFontReader(font) as reader:
        return [v.variant_id for v in reader.variants(ch)]


def _strokes(font: Path, ch: str, variant_id: int) -> list[list[list[int]]]:
    with HwFontReader(font) as reader:
        return next([s.pts.tolist() for s in v.strokes] for v in reader.variants(ch) if v.variant_id == variant_id)


def test_only_the_edited_variant_changes_and_restore_is_exact(tmp_path: Path) -> None:
    font = make_font(tmp_path / "a.hwfont")
    before, raw = dump(font), font.read_bytes()
    vid = _ids(font, "和")[1]

    first, second, back = (tmp_path / f"{n}.hwfont" for n in ("first", "second", "back"))
    edit_variant(font, first, vid, NEW)
    edit_variant(first, second, vid, OTHER)

    assert font.read_bytes() == raw
    assert _strokes(first, "和", vid) == [s.tolist() for s in NEW]
    after = dump(second)
    assert [r for r in after["variants"] if r[0] != vid] == [r for r in before["variants"] if r[0] != vid]
    assert {t: after[t] for t in ("glyphs", "kerning", "variant_assets")} == {
        t: before[t] for t in ("glyphs", "kerning", "variant_assets")
    }
    with HwFontReader(second) as reader:
        assert reader.verify().ok
        assert next(v for v in reader.variants("和") if v.variant_id == vid).source == "manual"
        assert reader.meta.content_sha256 != unedited_sha256(second)
    with HwFontReader(font) as reader:
        assert reader.meta.content_sha256 == unedited_sha256(second)
    assert edited_variants(second) == {vid: "和"}

    # Two edits later, still the very first version
    restore_variant(second, back, vid)
    assert dump(back) == before
    assert edited_variants(back) == {}
    with pytest.raises(KeyError):
        restore_variant(back, tmp_path / "again.hwfont", vid)


def test_unknown_variant_leaves_nothing_behind(tmp_path: Path) -> None:
    font = make_font(tmp_path / "a.hwfont")
    with pytest.raises(KeyError):
        edit_variant(font, tmp_path / "out.hwfont", 9999, NEW)
    assert not (tmp_path / "out.hwfont").exists()


@pytest.mark.parametrize(
    "strokes",
    [
        [],
        [np.array([[1, 1]])],
        [np.array([[0, 0], [1001, 5]])],
        [np.array([[-1, 0], [10, 5]])],
        [np.array([[7, 7], [7, 7]])],
        [np.zeros((121, 2), dtype=int) + [[5, 5]]],
        [np.array([[0, 0], [9, 9]])] * 65,
        [np.linspace([0, 0], [900, 900], 100).astype(int)] * 5,
    ],
)
def test_strokes_that_cannot_be_stored(strokes: list[np.ndarray]) -> None:
    with pytest.raises(ValueError):
        check_strokes(strokes)


def test_a_glyph_beyond_the_limits_may_stay_there() -> None:
    long = [np.linspace([0, 0], [900, 900], 200).astype(int)]
    check_strokes(long, allow=long)


def test_edits_are_carried_to_an_older_version_of_the_font(tmp_path: Path) -> None:
    from hwbuilder.qc_export import VariantCandidate
    from hwbuilder.supplement import merge_glyphs

    old = make_font(tmp_path / "old.hwfont")
    vid = _ids(old, "永")[0]
    merged, e1, e2 = (tmp_path / f"{n}.hwfont" for n in ("merged", "e1", "e2"))
    merge_glyphs(old, merged, {"书": [VariantCandidate(NEW, source="scan", quality=1.0)]})
    edit_variant(merged, e1, vid, NEW)
    edit_variant(e1, e2, _ids(e1, "书")[0], OTHER)

    assert lost_edits(old, e2) == ["书"]
    out = tmp_path / "out.hwfont"
    carry_edits(old, e2, out)
    assert edited_variants(out) == {vid: "永"}
    assert _strokes(out, "永", vid) == [s.tolist() for s in NEW]
    assert unedited_sha256(out) == unedited_sha256(old)
    restore_variant(out, tmp_path / "back.hwfont", vid)
    assert dump(tmp_path / "back.hwfont") == dump(old)


def test_an_edit_undone_since_the_backup_stays_undone(tmp_path: Path) -> None:
    font = make_font(tmp_path / "a.hwfont")
    vid = _ids(font, "永")[0]
    backup, current, out = (tmp_path / f"{n}.hwfont" for n in ("backup", "current", "out"))
    edit_variant(font, backup, vid, NEW)
    restore_variant(backup, current, vid)
    assert lost_edits(backup, current) == []
    carry_edits(backup, current, out)
    assert dump(out) == dump(font)


def test_edits_travel_with_the_file(tmp_path: Path) -> None:
    font = make_font(tmp_path / "a.hwfont")
    vid = _ids(font, "永")[0]
    edit_variant(font, tmp_path / "b.hwfont", vid, NEW)
    shutil.copyfile(tmp_path / "b.hwfont", tmp_path / "exported.hwfont")
    restore_variant(tmp_path / "exported.hwfont", tmp_path / "c.hwfont", vid)
    assert dump(tmp_path / "c.hwfont") == dump(font)
