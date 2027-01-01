"""Pictures with transparency or an orientation tag, turned PDF pages, equations with several fractions."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from PIL import Image, ImageDraw
import numpy as np
import pymupdf as fitz
import pytest

from inkcraft.api.routes.backgrounds import _store_background
from inkcraft.docparse.chart_extract import vectorize_raster_image
from inkcraft.docparse.formula_ocr import extract_pdf_native_math_blocks, normalize_math_unicode
from inkcraft.docparse.images import upright_size
from inkcraft.docparse.pdf_parser import parse_pdf
from inkcraft.layout.compose.reflow_helpers import resolve_wrap_band_for_obstacles


def _ring(path: Path, background: tuple[int, int, int, int]) -> Path:
    image = Image.new("RGBA", (200, 100), background)
    ImageDraw.Draw(image).ellipse((60, 20, 140, 80), outline=(0, 0, 0, 255), width=4)
    image.save(path)
    return path


@pytest.mark.parametrize("mode", ["outline", "hatch"])
def test_a_transparent_picture_is_drawn_like_one_on_white(tmp_path: Path, mode: str) -> None:
    drawn = [
        vectorize_raster_image(_ring(tmp_path / f"{i}.png", bg), [0, 0, 100, 50], render_mode=mode)
        for i, bg in enumerate([(0, 0, 0, 0), (255, 255, 255, 255)])
    ]
    assert drawn[0]
    assert len(drawn[0]) == len(drawn[1])
    for a, b in zip(*drawn, strict=True):
        np.testing.assert_allclose(a, b)


def test_a_transparent_page_background_stays_white(tmp_path: Path) -> None:
    raw = _ring(tmp_path / "in.png", (0, 0, 0, 0)).read_bytes()
    _store_background(raw, ".png", tmp_path / "out.png", 210.0, 297.0)
    with Image.open(tmp_path / "out.png") as stored:
        assert stored.getpixel((2, 2)) == (255, 255, 255)


def test_a_photo_is_drawn_the_way_it_is_shown(tmp_path: Path) -> None:
    image = Image.new("RGB", (200, 100), "white")
    ImageDraw.Draw(image).rectangle((10, 20, 60, 80), fill="black")  # left; above once it is turned
    exif = Image.Exif()
    exif[0x0112] = 6
    image.save(tmp_path / "photo.jpg", exif=exif)
    with Image.open(tmp_path / "photo.jpg") as stored:
        assert upright_size(stored) == (100, 200)
    points = np.vstack(vectorize_raster_image(tmp_path / "photo.jpg", [0, 0, 50, 100], render_mode="outline"))
    assert points[:, 1].max() < 40
    assert np.ptp(points[:, 0]) > 25


@pytest.mark.parametrize("turned", [0, 90, 180, 270])
def test_text_of_a_turned_page_lies_where_it_is_shown(tmp_path: Path, turned: int) -> None:
    pdf = fitz.open()
    page = pdf.new_page(width=842, height=595) if turned % 180 == 0 else pdf.new_page(width=595, height=842)
    page.set_rotation(turned)
    shown = fitz.Point(100, 200)
    page.insert_text(shown * page.derotation_matrix, "Turned page text", fontsize=14, rotate=turned)
    pdf.save(tmp_path / "in.pdf")
    doc = parse_pdf(tmp_path / "in.pdf", doc_id="doc", out_dir=tmp_path / "doc", use_mineru=False)
    assert (round(doc.pages[0].width_mm), round(doc.pages[0].height_mm)) == (297, 210)
    (block,) = doc.blocks
    assert block.plain_text() == "Turned page text"
    assert block.bbox_mm is not None
    x0, y0, x1, y1 = block.bbox_mm
    assert x0 == pytest.approx(35.3, abs=1.0)
    assert y0 < 70.6 < y1
    assert x1 - x0 > 25 and y1 - y0 < 10


def test_fractions_in_one_row_are_one_equation() -> None:
    page = fitz.open().new_page()

    def write(x: float, y: float, text: str) -> None:
        page.insert_text((x, y), text, fontsize=12)

    def fraction(x: float, y: float, top: str, bottom: str) -> None:
        write(x + 10, y - 8, top)
        page.draw_line((x, y - 4), (x + 25, y - 4))
        write(x + 10, y + 10, bottom)

    write(100, 200, "y =")
    fraction(125, 200, "a", "b")
    write(155, 200, "+")
    fraction(170, 200, "c", "d")
    write(100, 300, "z =")
    fraction(125, 300, "e", "f")
    blocks, boxes = extract_pdf_native_math_blocks(page)
    assert [b.latex for b in blocks] == [r"y = \frac{a}{b} + \frac{c}{d}", r"z = \frac{e}{f}"]
    assert len(boxes) == 2


def test_a_fullwidth_percent_sign_does_not_start_a_comment() -> None:
    assert normalize_math_unicode("5％+3%") == r"5\%+3\%"


def test_a_line_passing_two_pictures_keeps_clear_of_both() -> None:
    pictures = [SimpleNamespace(float_box_mm=box) for box in ([20, 50, 100, 80], [20, 80, 70, 110])]
    x0, width, jump = resolve_wrap_band_for_obstacles(pictures, 20, 170, 76, 84)
    assert (x0, x0 + width, jump) == (102.5, 190, None)
