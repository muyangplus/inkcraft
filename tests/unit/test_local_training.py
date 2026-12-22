"""Local handwriting training: stroke registration, the writer style model, and stroke-order data."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

from PIL import Image, ImageDraw
import numpy as np
import pytest

from hwbuilder import local_runner, stroke_data
from hwbuilder.__main__ import main as hwbuilder_main
from hwbuilder.local_runner import LocalBuildConfig, gb2312_level1, run_local_font_build
from hwbuilder.priors import load_builtin_priors
from hwbuilder.sheet_gen import DEFAULT_CORE_CHARSET
from hwbuilder.skel_tps import sample_polyline_fixed
from hwbuilder.skeleton_align import vectorize_glyph
from hwbuilder.style_model import MIN_TRAINING_GLYPHS, WriterStyleModel
from hwfont_sdk import HwFontReader

HANZI = {ch: st for ch, st in load_builtin_priors().items() if "\u4e00" <= ch <= "\u9fff"}


def _writer(strokes: list[np.ndarray]) -> list[np.ndarray]:
    """A made-up writer: slants right, drops the right-hand side, and squeezes the lower half."""
    out = []
    for s in strokes:
        x, y = np.asarray(s, dtype=np.float64).T / 1000.0
        out.append(np.column_stack([x - 0.18 * (y - 0.5), y + 0.10 * (x - 0.5) - 0.12 * y * y]) * 800 + 100)
    return out


def _unit(strokes: list[np.ndarray]) -> np.ndarray:
    pts = np.stack([sample_polyline_fixed(np.asarray(s, dtype=np.float64), 24) for s in strokes])
    lo, hi = pts.min((0, 1)), pts.max((0, 1))
    return (pts - (lo + hi) / 2) / (hi - lo).max() * 1000


def test_registration_puts_each_stroke_on_its_own_ink() -> None:
    wrong = total = 0
    for ch, template in HANZI.items():
        written = _writer(template)
        img = Image.new("L", (200, 200), 255)
        draw = ImageDraw.Draw(img)
        for s in written:
            draw.line([(x * 0.2, y * 0.2) for x, y in s], fill=0, width=5, joint="curve")
        res = vectorize_glyph(np.asarray(img), char=ch, priors=HANZI)
        assert res.method == "tps_template" and len(res.strokes) == len(written)
        errors = np.linalg.norm(_unit(res.strokes) - _unit(written), axis=2).mean(axis=1)
        wrong += int((errors > 60).sum())
        total += len(errors)
    assert wrong <= 0.08 * total


def test_style_model_carries_habits_to_unseen_glyphs() -> None:
    chars = list(HANZI)
    model = WriterStyleModel()
    report = model.fit([(HANZI[ch], _writer(HANZI[ch])) for ch in chars[:45]])
    assert report.applied and report.glyph_count == 45 and report.improvement_pct > 40

    before = after = 0.0
    for ch in chars[45:]:
        truth = _unit(_writer(HANZI[ch]))
        before += np.abs(_unit(HANZI[ch]) - truth).mean()
        after += np.abs(_unit(model.apply(HANZI[ch])) - truth).mean()
    assert after < 0.6 * before


def test_style_model_needs_enough_glyphs() -> None:
    model = WriterStyleModel()
    few = [(HANZI[ch], _writer(HANZI[ch])) for ch in list(HANZI)[: MIN_TRAINING_GLYPHS - 1]]
    assert not model.fit(few).applied
    template = few[0][0]
    assert all(np.array_equal(a, b) for a, b in zip(model.apply(template), template))


def test_sdt_is_dropped_unless_it_beats_the_template(monkeypatch: pytest.MonkeyPatch) -> None:
    pairs = [(HANZI[ch], _writer(HANZI[ch])) for ch in list(HANZI)[:24]]
    written = {id(t): w for t, w in pairs}

    def trainer(generate):
        return lambda _cfg: SimpleNamespace(
            fit=lambda *_a, **_k: None,
            generate_variants=lambda template, _style, **_k: generate(template),
        )

    monkeypatch.setattr(local_runner, "is_torch_available", lambda: True)
    cfg = LocalBuildConfig(writer_name="w")
    for generate, kept in [(lambda t: [], False), (lambda t: [written[id(t)]], True)]:
        monkeypatch.setattr(local_runner, "SDTTrainer", trainer(generate))
        assert (local_runner._train_sdt_if_useful(pairs, cfg) is not None) is kept


def test_gb2312_level1() -> None:
    chars = gb2312_level1()
    assert len(chars) == len(set(chars)) == 3755
    assert chars[0] == "啊" and chars[-1] == "座"


def _graphics_file(path: Path) -> bytes:
    """A small graphics.txt: every hanzi on the collection sheet, plus one that is not on it."""
    shapes = list(HANZI.values())
    sheet = [ch for ch in DEFAULT_CORE_CHARSET if "\u4e00" <= ch <= "\u9fff"]
    glyphs = {ch: HANZI.get(ch, shapes[i % len(shapes)]) for i, ch in enumerate(sheet)}
    assert "鼠" not in glyphs
    glyphs["鼠"] = HANZI["永"]
    lines = []
    for ch, strokes in glyphs.items():
        medians = [[[int(x * 1.024), int(900 - y * 1.024)] for x, y in s] for s in strokes]
        lines.append(json.dumps({"character": ch, "medians": medians}, ensure_ascii=False))
    path.write_text("\n".join(lines), encoding="utf-8")
    return path.read_bytes()


@pytest.fixture
def small_stroke_data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    src = tmp_path / "source.txt"
    raw = _graphics_file(src)
    monkeypatch.setattr(stroke_data, "STROKE_DATA_SHA256", hashlib.sha256(raw).hexdigest())
    monkeypatch.setattr(stroke_data, "STROKE_DATA_BYTES", len(raw))
    monkeypatch.setenv("INKCRAFT_STROKE_DATA_URL", src.as_uri())
    return src


def test_stroke_data_download_and_checksum(small_stroke_data: Path, tmp_path: Path) -> None:
    dest = stroke_data.stroke_data_path(tmp_path / "data")
    seen: list[int] = []
    stroke_data.download_stroke_data(dest, lambda done, _total: seen.append(done))
    assert stroke_data.is_stroke_data_ready(dest) and seen[-1] == dest.stat().st_size

    dest.unlink()
    small_stroke_data.write_bytes(b"x" * seen[-1])
    with pytest.raises(RuntimeError, match="校验失败"):
        stroke_data.download_stroke_data(dest)
    small_stroke_data.unlink()
    with pytest.raises(RuntimeError, match="下载标准笔顺数据失败"):
        stroke_data.download_stroke_data(dest)
    assert list(dest.parent.iterdir()) == []


def test_cli_imports_a_downloaded_file(
    small_stroke_data: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("INKCRAFT_DATA_DIR", str(tmp_path / "data"))
    assert hwbuilder_main(["stroke-data", "--from-file", str(small_stroke_data)]) == 0
    assert stroke_data.is_stroke_data_ready(stroke_data.stroke_data_path())
    assert hwbuilder_main(["stroke-data", "--from-file", str(tmp_path / "missing.txt")]) == 1


def test_build_trains_and_covers_unwritten_hanzi(small_stroke_data: Path, tmp_path: Path) -> None:
    out = tmp_path / "f.hwfont"
    res = run_local_font_build(
        out_hwfont=out,
        config=LocalBuildConfig(
            writer_name="测试", engine="local_cpu", variants_per_char=1, makemeahanzi_path=small_stroke_data
        ),
        demo_synthetic=True,
    )
    assert res.training.glyph_count >= MIN_TRAINING_GLYPHS
    with HwFontReader(out) as reader:
        assert "鼠" in reader.charset()
    assert res.variant_count == res.glyph_count  # one variant per character was asked for
