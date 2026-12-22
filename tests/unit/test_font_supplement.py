"""Adding missing glyphs to an existing font: scans in, original glyphs untouched."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pytest

from hwbuilder.glyph_size import printed_ink_box
from hwbuilder.qc_export import VariantCandidate
from hwbuilder.supplement import merge_glyphs, read_supplement_scans
from hwfont_sdk import HwFontMeta, HwFontReader, HwFontWriter
from inkcraft.writers.registry import WriterRegistry
from supplement_helpers import LINE, dump, make_font, make_sheet, scan


def test_merge_keeps_every_original_row(tmp_path: Path) -> None:
    font = make_font(tmp_path / "a.hwfont")
    before, raw = dump(font), font.read_bytes()
    out = tmp_path / "b.hwfont"
    meta = merge_glyphs(font, out, {"中": [VariantCandidate(LINE, source="scan")], "，": [VariantCandidate(LINE)]})

    assert font.read_bytes() == raw
    after = dump(out)
    for table, rows in before.items():
        assert [r for r in after[table] if r in rows] == rows
    assert len(after["variants"]) == len(before["variants"]) + 2
    with HwFontReader(font) as old, HwFontReader(out) as new:
        assert new.verify().ok and new.kerning("永", "和") == -30
        assert new.charset() == old.charset() | set("中，")
        changed = {"glyph_count", "variant_count", "coverage", "content_sha256"}
        assert new.meta.model_dump(exclude=changed) == old.meta.model_dump(exclude=changed)
        assert (meta.glyph_count, meta.variant_count, meta.coverage.cjk, meta.coverage.punct) == (6, 14, 5, 1)


def test_merge_refuses_existing_glyphs_and_cleans_up(tmp_path: Path) -> None:
    font = make_font(tmp_path / "a.hwfont")
    out = tmp_path / "b.hwfont"
    with pytest.raises(ValueError, match="不能覆盖"):
        merge_glyphs(font, out, {"永": [VariantCandidate(LINE)]})
    with pytest.raises(ValueError):
        merge_glyphs(font, out, {"中": [VariantCandidate([np.array([[1, 1]])])]})
    assert not out.exists()


def test_scans_give_a_verdict_per_character(tmp_path: Path) -> None:
    font = make_font(tmp_path / "a.hwfont")
    manifest, pdf = make_sheet(tmp_path, "永中国学习工，1a", repeats=2)
    scans = scan(manifest, pdf, tmp_path / "scans", leave_blank="国")
    res = read_supplement_scans(font, manifest, [(0, scans[0])], ocr_fn=lambda _img: [("学", 1.0), ("中", 0.9)])
    status = {r.char: r.status for r in res.reports}
    assert status["永"] == "exists" and status["国"] == "blank"
    assert status["中"] == status["学"] == "added"
    assert status["习"] == "ocr_failed"  # the stub reads every glyph as one of two others
    assert set(res.char_variants) == {"中", "学"}
    assert all(v[0].source == "scan" and len(v) <= 3 for v in res.char_variants.values())
    assert any(c.source == "generated" for v in res.char_variants.values() for c in v)


def test_new_glyphs_match_the_size_of_the_font(tmp_path: Path) -> None:
    small = [np.array([[300, 300], [700, 700]])]
    writer = HwFontWriter(tmp_path / "s.hwfont", HwFontMeta(writer_name="小"))
    for ch in "永和九年岁在癸丑力实验":
        writer.add_variant(ch, small)
    font = writer.finalize()
    manifest, pdf = make_sheet(tmp_path, "中，1a")
    res = read_supplement_scans(font, manifest, [(0, scan(manifest, pdf, tmp_path / "s")[0])])

    def box(ch: str) -> tuple[np.ndarray, np.ndarray]:
        pts = np.vstack(res.char_variants[ch][0].strokes)
        return pts.min(axis=0), pts.max(axis=0)

    lo, hi = box("中")
    assert (hi - lo).max() == pytest.approx(400, abs=15) and (lo + hi)[1] / 2 == pytest.approx(500, abs=15)
    lo, hi = box("，")
    assert (hi - lo).max() < 300 and lo[1] > 600  # small, at the baseline
    lo, hi = box("1")
    assert hi[1] == pytest.approx(800, abs=25)
    assert printed_ink_box("\U00020bb7") is None


def test_pages_are_told_apart(tmp_path: Path) -> None:
    font = make_font(tmp_path / "a.hwfont")
    manifest, pdf = make_sheet(tmp_path, "中国学习工程实验数学模型", rows=1)
    assert len(manifest.pages) == 2
    scans = scan(manifest, pdf, tmp_path / "scans")
    res = read_supplement_scans(font, manifest, [(1, scans[1])])
    first, second = ({c.char for c in p.cells} for p in manifest.pages)
    status = {r.char: r.status for r in res.reports}
    assert {status[c] for c in first - second} == {"not_scanned"}
    assert {status[c] for c in second} == {"added"}

    from PIL import Image

    Image.new("RGB", (900, 1200), "white").save(tmp_path / "blank.png")
    (tmp_path / "x.png").write_bytes(b"not an image")
    for bad in ("blank.png", "x.png"):
        res = read_supplement_scans(font, manifest, [(0, tmp_path / bad)])
        assert not res.char_variants
        assert {r.status for r in res.reports if r.char in first} == {"page_unreadable"}


def test_replacing_a_font_in_use(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    font = make_font(tmp_path / "fonts" / "a.hwfont")
    reg = WriterRegistry(tmp_path / "fonts")
    old = reg.get("w1")
    assert old is not None
    merged = tmp_path / "m.hwfont"
    merge_glyphs(font, merged, {"中": [VariantCandidate(LINE)]})
    assert reg.replace_file("w1", merged).glyph_count == 5
    new = reg.get("w1")
    assert new is not None and new.has("中") and new.path == font
    # A layout that started with the old version can finish with it
    assert old.variants("和") and not old.has("中")
    assert [p.name for p in font.parent.iterdir()] == ["a.hwfont"]

    other = make_font(tmp_path / "other.hwfont", writer_id="w2")
    with pytest.raises(ValueError, match="未替换"):
        reg.replace_file("w1", other)
    (tmp_path / "broken").write_bytes(b"x")
    with pytest.raises(Exception):
        reg.replace_file("w1", tmp_path / "broken")

    def fail(*_a: Any) -> None:
        raise OSError("disk full")

    monkeypatch.setattr("inkcraft.writers.registry.os.replace", fail)
    with pytest.raises(OSError):
        reg.replace_file("w1", merged)
    still = reg.get("w1")
    assert still is not None and still.verify().ok and still.variants("中")
    reg.close()
