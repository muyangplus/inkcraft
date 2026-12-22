"""Scans are matched to sheet pages by the printed page ID, not by the order they were uploaded in."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, UnidentifiedImageError
import numpy as np
import pymupdf
import pytest

from hwbuilder.segment import (
    SegmentConfig,
    align_scan_to_manifest,
    assign_scan_pages,
    identify_scan_pages,
    read_page_index,
)
from hwbuilder.sheet_gen import SheetConfig, SheetManifest, generate_collection_sheets, page_id_boxes_mm

DPI = 150
CFG = SegmentConfig(target_dpi=DPI)


@pytest.fixture(scope="module")
def sheets(tmp_path_factory: pytest.TempPathFactory) -> tuple[SheetManifest, list[Image.Image]]:
    out = tmp_path_factory.mktemp("sheets")
    chars = "".join(chr(0x4E00 + i) for i in range(4 * 5 * 6))
    manifest = generate_collection_sheets(
        chars, out_dir=out, config=SheetConfig(writer_name="w", rows=5, cols=4), render_previews=False
    )
    images = []
    with pymupdf.open(out / manifest.pdf_path) as doc:
        for page in doc:
            pix = page.get_pixmap(dpi=DPI)
            images.append(Image.frombytes("RGB", (pix.width, pix.height), pix.samples))
    assert len(images) == len(manifest.pages) >= 6
    return manifest, images


def _scanned(img: Image.Image, seed: int = 0) -> Image.Image:
    """Tilted, blurred, yellowish and noisy, like a cheap scanner."""
    rng = np.random.default_rng(seed)
    img = img.rotate(float(rng.uniform(-1.5, 1.5)), resample=Image.Resampling.BILINEAR, fillcolor=(245, 244, 240))
    arr = np.asarray(img.filter(ImageFilter.GaussianBlur(1.0)), dtype=np.float64)
    arr = arr * [0.93, 0.91, 0.84] + rng.normal(0, 6, arr.shape)
    return Image.fromarray(arr.clip(0, 255).astype(np.uint8))


def _hide_page_id(img: Image.Image, manifest: SheetManifest) -> Image.Image:
    img = img.copy()
    k = img.width / manifest.page_width_mm
    boxes = page_id_boxes_mm(manifest.page_width_mm)
    ImageDraw.Draw(img).rectangle(
        [(boxes[0][0] - 1) * k, (boxes[0][1] - 1) * k, (boxes[-1][2] + 1) * k, (boxes[-1][3] + 1) * k], fill="white"
    )
    return img


def _save(images: list[Image.Image], folder: Path) -> list[Path]:
    paths = [folder / f"scan_{i}.png" for i in range(len(images))]
    for img, path in zip(images, paths):
        img.save(path)
    return paths


def test_page_id_is_read_from_every_scan(sheets: tuple[SheetManifest, list[Image.Image]]) -> None:
    manifest, images = sheets
    for i, img in enumerate(images):
        aligned, method = align_scan_to_manifest(_scanned(img, i), manifest, CFG)
        assert method != "fallback_resize"
        assert read_page_index(aligned, manifest) == i


def test_shuffled_and_partial_uploads_land_on_their_pages(
    sheets: tuple[SheetManifest, list[Image.Image]], tmp_path: Path
) -> None:
    manifest, images = sheets
    order = [4, 0, 3, 3]
    paths = _save([_scanned(images[p], i) for i, p in enumerate(order)], tmp_path)
    assert assign_scan_pages(paths, manifest, CFG) == order


def test_an_illegible_page_id_is_not_guessed(sheets: tuple[SheetManifest, list[Image.Image]]) -> None:
    manifest, images = sheets
    aligned, _ = align_scan_to_manifest(_scanned(_hide_page_id(images[2], manifest)), manifest, CFG)
    assert read_page_index(aligned, manifest) is None
    assert read_page_index(Image.new("RGB", aligned.size, "white"), manifest) is None
    assert read_page_index(Image.new("RGB", aligned.size, "black"), manifest) is None


def test_scans_without_a_page_id_fill_the_remaining_pages(
    sheets: tuple[SheetManifest, list[Image.Image]], tmp_path: Path
) -> None:
    manifest, images = sheets
    n = len(manifest.pages)
    blank = [_hide_page_id(img, manifest) for img in images]
    assert assign_scan_pages(_save(blank, tmp_path), manifest, CFG) == list(range(n))
    # The second scan is legibly page 1, so the first one must be something else.
    paths = _save([blank[1], images[0]], tmp_path)
    assert assign_scan_pages(paths, manifest, CFG) == [1, 0]
    assert assign_scan_pages(_save([*images, blank[0]], tmp_path), manifest, CFG) == [*range(n), None]


def test_identifying_pages_never_guesses(sheets: tuple[SheetManifest, list[Image.Image]], tmp_path: Path) -> None:
    manifest, images = sheets
    paths = _save([images[3], _hide_page_id(images[0], manifest), images[1], images[3]], tmp_path)
    tiny = tmp_path / "tiny.png"
    Image.new("RGB", (1, 1)).save(tiny)
    text = tmp_path / "text.png"
    text.write_text("not an image")
    cut = tmp_path / "cut.png"
    cut.write_bytes(paths[0].read_bytes()[:5000])
    empty = tmp_path / "empty.png"
    empty.touch()
    scans = [*paths, tiny, text, cut, empty]
    assert identify_scan_pages(scans, manifest) == [3, None, 1, 3, None, None, None, None]
    # The full build keeps failing on a file that is no image
    with pytest.raises(UnidentifiedImageError):
        assign_scan_pages([paths[0], text], manifest)
