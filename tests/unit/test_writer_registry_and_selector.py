"""Writer registry hot-plugging and glyph variant selection."""

from __future__ import annotations

import os
from pathlib import Path
import threading

import numpy as np
import pytest

from hwfont_sdk import HwFontMeta, HwFontReader, HwFontWriter
from inkcraft.writers.registry import WriterRegistry
from inkcraft.writers.selector import MixedVariantSelector, VariantSelector


def _font(path: Path, writer_id: str, *, chars: str = "永", variants: int = 1, **meta) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    writer = HwFontWriter(path, HwFontMeta(writer_name=writer_id, writer_id=writer_id, **meta))
    for ch in chars:
        for i in range(variants):
            writer.add_variant(ch, [np.array([[100 + i * 40, 200], [800, 600]])])
    return writer.finalize()


@pytest.fixture
def registry(tmp_path: Path):
    changes: list[str | None] = []
    reg = WriterRegistry(tmp_path / "fonts", on_change=changes.append)
    reg.changes = changes  # type: ignore[attr-defined]
    yield reg
    reg.close()


def test_rescan_adds_prunes_and_skips_invalid_files(registry: WriterRegistry) -> None:
    assert registry.get() is None
    path = _font(registry.fonts_dir / "a.hwfont", "a")
    (registry.fonts_dir / "broken.hwfont").write_bytes(b"not sqlite")
    assert [m.writer_id for m in registry.rescan()] == ["a"]
    assert registry.active_writer_id == "a"

    _font(registry.fonts_dir / "b.hwfont", "b")
    path.unlink()
    assert [m.writer_id for m in registry.rescan()] == ["b"]
    assert registry.active_writer_id == "b"  # active writer moved off the removed file


def test_user_writer_is_preferred_over_demo_writers(tmp_path: Path) -> None:
    fonts = tmp_path / "fonts"
    _font(fonts / "a_demo.hwfont", "demo", builder="generate_demo_writers 1.0")
    _font(fonts / "z_mine.hwfont", "mine")
    reg = WriterRegistry(fonts)
    assert reg.active_writer_id == "mine"
    reg.close()


def test_import_activate_and_delete(registry: WriterRegistry, tmp_path: Path) -> None:
    registry.import_file(_font(tmp_path / "up1", "a"), "../../a")
    assert (registry.fonts_dir / "a.hwfont").is_file()  # directories stripped, suffix added
    registry.import_file(_font(tmp_path / "up2", "b"), "b.hwfont")

    registry.set_active("b")
    assert registry.changes == ["b"]  # type: ignore[attr-defined]
    with pytest.raises(PermissionError):
        registry.delete("b")
    with pytest.raises(PermissionError):
        registry.delete("a", protected_ids={"a"})
    with pytest.raises(KeyError):
        registry.set_active("nobody")

    assert registry.delete("a")
    assert not (registry.fonts_dir / "a.hwfont").exists()
    assert [m.writer_id for m in registry.rescan()] == ["b"]


def test_reimport_under_same_filename_replaces_writer(registry: WriterRegistry, tmp_path: Path) -> None:
    registry.import_file(_font(tmp_path / "v1", "a", version="1.0.0"), "a.hwfont")
    registry.import_file(_font(tmp_path / "v2", "a", version="2.0.0", chars="永和"), "a.hwfont")
    reader = registry.get("a")
    assert reader is not None and reader.meta.version == "2.0.0" and reader.has("和")
    assert len(registry.list_writers()) == 1


def test_another_writers_font_of_the_same_name_is_kept(registry: WriterRegistry, tmp_path: Path) -> None:
    """Every build makes a new writer, so building "张三" again used to overwrite the first font."""
    for i, wid in enumerate(["a", "b", "c"]):
        registry.import_file(_font(tmp_path / f"v{i}", wid), "张三.hwfont")
    assert {m.writer_id for m in registry.list_writers()} == {"a", "b", "c"}
    assert {p.name for p in registry.fonts_dir.glob("*")} == {"张三.hwfont", "张三_2.hwfont", "张三_3.hwfont"}
    registry.import_file(_font(tmp_path / "b2", "b", version="2.0.0"), "张三_2.hwfont")
    assert len(registry.list_writers()) == 3
    assert registry.get("b").meta.version == "2.0.0"  # type: ignore[union-attr]


def test_an_import_that_fails_halfway_keeps_the_font_in_use(
    registry: WriterRegistry, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    registry.import_file(_font(tmp_path / "v1", "a"), "a.hwfont")

    def full_disk(_src: Path, dst: Path) -> None:
        Path(dst).write_bytes(b"SQLite")
        raise OSError("No space left on device")

    monkeypatch.setattr("inkcraft.writers.registry.shutil.copy2", full_disk)
    with pytest.raises(OSError, match="No space"):
        registry.import_file(_font(tmp_path / "v2", "a", chars="永和"), "a.hwfont")
    registry.rescan()
    reader = registry.get("a")
    assert reader is not None and reader.charset() == {"永"}
    assert [p.name for p in registry.fonts_dir.iterdir()] == ["a.hwfont"]


def _overwrite(source: Path, target: Path, *, by_rename: bool) -> None:
    if by_rename:
        os.replace(source, target)
    else:
        target.write_bytes(source.read_bytes())


@pytest.mark.parametrize("by_rename", [False, True])
def test_a_font_file_overwritten_on_disk_is_loaded_again(tmp_path: Path, by_rename: bool) -> None:
    updates: list[str] = []
    registry = WriterRegistry(tmp_path / "fonts", on_update=updates.append)
    path = _font(registry.fonts_dir / "a.hwfont", "a")
    registry.rescan()
    old = registry.get("a")
    assert old is not None and old.charset() == {"永"}

    _overwrite(_font(tmp_path / "new.hwfont", "a", chars="永和九"), path, by_rename=by_rename)
    registry.rescan()
    new = registry.get("a")
    assert new is not None and new.charset() == set("永和九")
    assert updates == ["a"] and registry.active_writer_id == "a"
    registry.rescan()
    assert registry.get("a") is new and updates == ["a"], "an unchanged file is not loaded again"
    registry.close()


def test_a_half_copied_font_file_waits_for_the_rest(tmp_path: Path) -> None:
    registry = WriterRegistry(tmp_path / "fonts")
    path = _font(registry.fonts_dir / "a.hwfont", "a")
    registry.rescan()
    full = _font(tmp_path / "new.hwfont", "b", chars="永和九").read_bytes()
    path.write_bytes(full[: len(full) // 2])
    registry.rescan()
    assert [m.writer_id for m in registry.list_writers()] == ["a"]
    path.write_bytes(full)
    registry.rescan()
    assert [m.writer_id for m in registry.list_writers()] == ["b"]
    assert registry.active_writer_id == "b"
    registry.close()


def test_the_folder_watcher_notices_an_overwritten_font(tmp_path: Path) -> None:
    pytest.importorskip("watchdog")
    updated = threading.Event()
    registry = WriterRegistry(tmp_path / "fonts", on_update=lambda _wid: updated.set())
    path = _font(registry.fonts_dir / "a.hwfont", "a")
    registry.rescan()
    registry.start_watching()
    try:
        _overwrite(_font(tmp_path / "new.hwfont", "a", chars="永和九"), path, by_rename=False)
        assert updated.wait(20.0)
        reader = registry.get("a")
        assert reader is not None and reader.charset() == set("永和九")
    finally:
        registry.close()


def test_unused_name_counts_up(registry: WriterRegistry, tmp_path: Path) -> None:
    assert registry.unused_name("张三") == "张三"
    for i, name in enumerate(["张三", "张三 (2)"]):
        registry.import_file(_font(tmp_path / f"n{i}", name), f"{i}.hwfont")
    assert registry.unused_name("张三") == "张三 (3)"


@pytest.fixture
def six(tmp_path: Path):
    with HwFontReader(_font(tmp_path / "six.hwfont", "six", variants=6)) as reader:
        yield reader


def _pick(sel, n: int, ch: str = "永") -> list[int]:
    rng = np.random.default_rng(7)
    return [sel.select(ch, rng).variant_id for _ in range(n)]


def test_random_no_repeat_window(six: HwFontReader) -> None:
    ids = _pick(VariantSelector(six, no_repeat_window=3), 200)
    assert set(ids) == {v.variant_id for v in six.variants("永")}
    assert all(ids[i] not in ids[max(0, i - 3) : i] for i in range(len(ids)))


def test_window_wider_than_variant_count_still_avoids_immediate_repeat(six: HwFontReader) -> None:
    ids = _pick(VariantSelector(six, no_repeat_window=20), 80)
    assert all(a != b for a, b in zip(ids, ids[1:]))


def test_round_robin_cycles_all_variants(six: HwFontReader) -> None:
    ids = _pick(VariantSelector(six, strategy="round_robin"), 12)
    assert ids[:6] == ids[6:] and len(set(ids)) == 6


def test_clone_does_not_share_history(six: HwFontReader) -> None:
    sel = VariantSelector(six, strategy="round_robin")
    first = _pick(sel, 2)
    assert _pick(sel.clone(), 2) == first
    assert _pick(sel, 2) != first


@pytest.mark.parametrize(
    ("policy", "advance", "has_strokes"),
    [("blank", 1000, False), ("skip", 0, False), ("box", None, True), ("builtin_single_line", None, True)],
)
def test_fallback_policies(six: HwFontReader, policy: str, advance: int | None, has_strokes: bool) -> None:
    sel = VariantSelector(six, fallback_policy=policy)  # type: ignore[arg-type]
    glyph = sel.select("和", np.random.default_rng(0))
    assert glyph is not None and glyph.is_fallback
    assert bool(glyph.strokes) is has_strokes
    if advance is not None:
        assert glyph.advance_u == advance
    assert sel.fallback_counts == {"和": 1}


def test_spaces_never_count_as_missing(six: HwFontReader) -> None:
    sel = VariantSelector(six)
    rng = np.random.default_rng(0)
    assert sel.select(" ", rng).advance_u == 360
    assert sel.select("\u3000", rng).advance_u == 1000
    assert sel.select("", rng) is None
    assert sel.fallback_counts == {}


def test_mixed_selector_rescales_secondary_writer_to_primary_baseline(tmp_path: Path) -> None:
    a = HwFontReader(_font(tmp_path / "a.hwfont", "a", chars="永"))
    b = HwFontReader(_font(tmp_path / "b.hwfont", "b", chars="和"))
    # b: 500 units/em with baseline 300 -> scale 2, baseline shift 800 - 300 * 2 = 200
    mixed = MixedVariantSelector([(VariantSelector(a), 1.0, 1000.0, 800.0), (VariantSelector(b), 1.0, 500.0, 300.0)])
    glyph = mixed.select("和", np.random.default_rng(0))
    assert glyph is not None and not glyph.is_fallback
    assert glyph.strokes[0].tolist() == [[200.0, 600.0], [1600.0, 1400.0]]
    assert mixed.select("缺", np.random.default_rng(0)).is_fallback
    assert mixed.fallback_counts == {"缺": 1}
    a.close()
    b.close()


def test_mixed_selector_requires_members() -> None:
    with pytest.raises(ValueError):
        MixedVariantSelector([])
