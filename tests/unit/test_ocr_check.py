"""Readability (OCR) gate of the `.hwfont` export."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image
import pytest

from hwbuilder import local_runner
from hwbuilder.local_runner import LocalBuildConfig, run_local_font_build
from hwbuilder.ocr_check import GlyphRecognizer, is_ocr_available, load_glyph_recognizer
from hwbuilder.priors import load_builtin_priors
from hwbuilder.qc_export import (
    OCR_MISS,
    QCConfig,
    VariantCandidate,
    export_hwfont_detailed,
    qc_variant,
    render_strokes_bitmap,
)
from hwfont_sdk import HwFontMeta, HwFontReader

PRIORS = load_builtin_priors()
STRICT = QCConfig(ocr_reject_on_miss=True, min_chamfer_diversity_u=0.0)
SCRIBBLE = [np.array([[100, 100], [900, 140], [120, 200]]), np.array([[100, 860], [880, 900]])]

needs_model = pytest.mark.skipif(not is_ocr_available(), reason="ocr extra not installed")


class FakeRecognizer:
    """Reads a bitmap as `char` when it equals the rendering of the known-good strokes."""

    def __init__(self, good: dict[str, list[np.ndarray]], unsupported: str = "") -> None:
        self._good = {self._key(qc_variant(ch, s).cleaned_strokes): ch for ch, s in good.items()}
        self._unsupported = unsupported

    @staticmethod
    def _key(strokes: list[np.ndarray]) -> bytes:
        return render_strokes_bitmap(strokes, size=128, stroke_width=3).tobytes()

    def supports(self, char: str) -> bool:
        return char not in self._unsupported

    def __call__(self, image: Image.Image) -> list[tuple[str, float]]:
        return [(self._good.get(image.tobytes(), ""), 0.9)]


def _meta() -> HwFontMeta:
    return HwFontMeta(writer_name="测试")


def test_unreadable_glyph_is_left_out_and_reported(tmp_path: Path) -> None:
    res = export_hwfont_detailed(
        _meta(),
        {"永": [PRIORS["永"]], "和": [SCRIBBLE]},
        tmp_path / "a.hwfont",
        qc_config=STRICT,
        ocr_fn=FakeRecognizer({"永": PRIORS["永"]}),
    )
    assert res.ocr_dropped_chars == ["和"]
    assert (res.ocr_rejected_variants, res.rejected_variants, res.accepted_variants) == (1, 1, 1)
    with HwFontReader(res.out_path) as reader:
        assert reader.charset() == {"永"}


def test_resampling_replaces_unreadable_variant(tmp_path: Path) -> None:
    calls: list[tuple[str, int, int]] = []

    def resample(ch: str, missing: int, accepted: list[VariantCandidate]) -> list[VariantCandidate]:
        calls.append((ch, missing, len(accepted)))
        return [VariantCandidate(strokes=PRIORS[ch])]

    res = export_hwfont_detailed(
        _meta(),
        {"永": [PRIORS["永"]], "和": [VariantCandidate(strokes=SCRIBBLE, source="scan")]},
        tmp_path / "a.hwfont",
        qc_config=STRICT,
        ocr_fn=FakeRecognizer({ch: PRIORS[ch] for ch in "永和"}),
        resample_fn=resample,
    )
    assert calls == [("和", 1, 0)]
    assert res.ocr_dropped_chars == [] and res.ocr_rejected_variants == 1
    with HwFontReader(res.out_path) as reader:
        assert reader.charset() == {"永", "和"}


def test_unsupported_char_is_not_judged() -> None:
    res = qc_variant("和", SCRIBBLE, ocr_fn=FakeRecognizer({}, unsupported="和"), config=STRICT)
    assert res.passed and res.ocr_hit is None
    assert OCR_MISS in qc_variant("和", SCRIBBLE, ocr_fn=FakeRecognizer({}), config=STRICT).reasons


def _build(tmp_path: Path, **kwargs: str) -> local_runner.LocalBuildResult:
    cfg = LocalBuildConfig(
        writer_name="测试", engine="local_cpu", variants_per_char=1, target_preset="quick", **kwargs
    )
    return run_local_font_build(out_hwfont=tmp_path / "f.hwfont", config=cfg, demo_synthetic=True)


def test_build_modes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(local_runner, "load_glyph_recognizer", lambda: None)
    with pytest.raises(RuntimeError, match="识字检查不可用"):
        _build(tmp_path, ocr_check="on")

    # Demo scans contain placeholder shapes, so `auto` leaves them alone
    monkeypatch.setattr(local_runner, "load_glyph_recognizer", lambda: FakeRecognizer({}))
    res = _build(tmp_path)
    assert not res.ocr_checked and res.ocr_rejected_variants == 0 and res.verify_report.ok

    with pytest.raises(RuntimeError, match="所有字都没有通过识字检查"):
        _build(tmp_path, ocr_check="on")
    assert not (tmp_path / "f.hwfont").exists()


@needs_model
def test_bundled_model_separates_good_from_broken_glyphs() -> None:
    recognizer = load_glyph_recognizer()
    assert isinstance(recognizer, GlyphRecognizer)
    assert recognizer.supports("永")
    assert not any(recognizer.supports(ch) for ch in ("一", "A", "0", "，", "亓", "龘", ""))

    chars = [ch for ch in PRIORS if recognizer.supports(ch)]
    assert len(chars) >= 40
    rng = np.random.default_rng(3)
    good = broken = 0
    for ch in chars:
        strokes = PRIORS[ch]
        good += bool(qc_variant(ch, strokes, ocr_fn=recognizer, config=STRICT).ocr_hit)
        scattered = [np.clip(s + rng.uniform(-300, 300, 2), 0, 1000) for s in strokes]
        broken += bool(qc_variant(ch, scattered, ocr_fn=recognizer, config=STRICT).ocr_hit)
    assert good >= 0.95 * len(chars)
    assert broken <= 0.25 * len(chars)


@needs_model
def test_demo_build_with_real_model(tmp_path: Path) -> None:
    res = _build(tmp_path, ocr_check="on")
    assert res.verify_report.ok and res.ocr_checked
    assert res.glyph_count + len(res.ocr_dropped_chars) >= 60
