"""Whole-font builds: natural sizes, and scans whose corner marks cannot be relied on."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw
import numpy as np
import pytest

from hwbuilder.glyph_size import printed_ink_box
from hwbuilder.local_runner import LocalBuildConfig, LocalBuildResult, run_local_font_build
from hwbuilder.segment import SegmentConfig, align_scan_to_manifest
from hwbuilder.sheet_gen import SheetManifest
from hwfont_sdk import HwFontReader
from supplement_helpers import make_sheet, scan

CORNERS = ("tl", "tr", "br", "bl")


def _build(tmp_path: Path, manifest: SheetManifest, scans: list[Path], variants: int = 1) -> LocalBuildResult:
    cfg = LocalBuildConfig(
        writer_name="测试",
        engine="local_cpu",
        ocr_check="off",
        target_preset="scanned_only",
        variants_per_char=variants,
    )
    return run_local_font_build(
        out_hwfont=tmp_path / "f.hwfont", config=cfg, manifest=manifest, scan_paths=scans, work_dir=tmp_path / "w"
    )


def _erase_marks(path: Path, manifest: SheetManifest, keys: tuple[str, ...] = CORNERS) -> Image.Image:
    with Image.open(path) as img:
        page = img.convert("RGB")
    k = page.width / manifest.page_width_mm
    for key in keys:
        cx, cy, size = manifest.fiducials_mm[key]
        half = size / 2 + 3
        ImageDraw.Draw(page).rectangle([(cx - half) * k, (cy - half) * k, (cx + half) * k, (cy + half) * k], "white")
    page.save(path)
    return page


def test_punctuation_and_digits_keep_their_printed_size(tmp_path: Path) -> None:
    manifest, pdf = make_sheet(tmp_path, "永中国，。1a")
    res = _build(tmp_path, manifest, scan(manifest, pdf, tmp_path / "s"), variants=3)
    assert res.skipped_scans == []
    with HwFontReader(res.out_hwfont) as font:

        def box(ch: str) -> tuple[np.ndarray, np.ndarray]:
            pts = np.vstack([s.pts for s in font.variants(ch)[0].strokes])
            return pts.min(axis=0), pts.max(axis=0)

        lo, hi = box("永")
        assert (hi - lo).max() > 800
        for ch in "，。1a":
            printed = printed_ink_box(ch)
            assert printed is not None
            lo, hi = box(ch)
            assert lo[1] >= printed[1] - 15 and hi[1] <= printed[3] + 15, ch
            assert lo[0] >= printed[0] - 15 and hi[0] <= printed[2] + 15, ch
            assert len(font.variants(ch)) >= 2, "small glyphs vary less, but still vary"


def test_a_scan_without_corner_marks_is_left_out_and_named(tmp_path: Path) -> None:
    manifest, pdf = make_sheet(tmp_path, "永中国学习工程实验数学模型时间速", rows=1)
    scans = scan(manifest, pdf, tmp_path / "s")
    assert len(scans) >= 2
    _erase_marks(scans[0], manifest)
    res = _build(tmp_path, manifest, scans)
    assert [(s.index, s.reason) for s in res.skipped_scans] == [(0, "no_marks")]
    assert "第 1 张" in res.skipped_scans[0].describe() and "定位标记" in res.skipped_scans[0].describe()
    others = {c.char for page in manifest.pages[1:] for c in page.cells}
    with HwFontReader(res.out_hwfont) as font:
        assert font.charset() and font.charset() <= others


def test_a_build_without_any_usable_scan_fails_clearly(tmp_path: Path) -> None:
    manifest, pdf = make_sheet(tmp_path, "永中国")
    scans = scan(manifest, pdf, tmp_path / "s")
    _erase_marks(scans[0], manifest)
    with pytest.raises(RuntimeError, match="没有可用的扫描件.*第 1 张.*四角"):
        _build(tmp_path, manifest, scans)
    assert not (tmp_path / "f.hwfont").exists()


def test_handwriting_or_a_turned_page_does_not_pass_for_corner_marks(tmp_path: Path) -> None:
    manifest, pdf = make_sheet(tmp_path, "永中国")
    path = scan(manifest, pdf, tmp_path / "s")[0]
    cfg = SegmentConfig(target_dpi=150)

    def method(img: Image.Image) -> str:
        return align_scan_to_manifest(img, manifest, cfg)[1]

    with Image.open(path) as img:
        good = img.convert("RGB")
    assert method(good) != "fallback_resize"
    turned = good.rotate(180)
    assert method(turned) in ("fallback_resize", "cv2_aruco")  # OpenCV can tell which mark is which

    page = _erase_marks(path, manifest, ("tl",))
    k = page.width / manifest.page_width_mm
    cx, cy, size = manifest.fiducials_mm["tl"]
    x0, y0, x1, y1 = ((v * k) for v in (cx - size / 2, cy - size / 2, cx + size / 2, cy + size / 2))
    draw = ImageDraw.Draw(page)
    draw.rectangle([x0, y0, x1, y1], outline="black", width=12)  # 日, about as large as a mark
    draw.line([x0, (y0 + y1) / 2, x1, (y0 + y1) / 2], fill="black", width=12)
    assert method(page) == "fallback_resize"
