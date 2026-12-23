"""PDF and SVG exports of composed pages: geometry, ink, and the underlay below the strokes."""

from __future__ import annotations

from pathlib import Path
import xml.etree.ElementTree as ET

import fitz
from PIL import Image
import pytest

from inkcraft.api.schemas import ComposedPage, PageConfig, StrokeItem
from inkcraft.layout.vector_export import Underlay, background_rect_mm, export_pdf, export_svg

MM = 72 / 25.4
SVG = "{http://www.w3.org/2000/svg}"
INK = "#1B365D"
INK_RGB = (0x1B / 255, 0x36 / 255, 0x5D / 255)


def _page(*strokes: list[float], index: int = 0, w: float = 210, h: float = 297) -> ComposedPage:
    return ComposedPage(
        page_index=index,
        width_mm=w,
        height_mm=h,
        strokes=[StrokeItem(id=i, block_id="b", kind="text", pts=p) for i, p in enumerate(strokes)],
    )


def _pdf(*pages: tuple[ComposedPage, Underlay | None], title: str = "t") -> fitz.Document:
    return fitz.open(stream=export_pdf(pages, ink=INK, title=title), filetype="pdf")


@pytest.fixture
def green(tmp_path: Path) -> Path:
    path = tmp_path / "green.png"
    Image.new("RGB", (40, 40), (0, 128, 0)).save(path)
    return path


def test_pdf_strokes_match_the_page() -> None:
    strokes = [[10, 20, 30.126, 20, 30, 45.5], [5, 5], [100, 290, 200, 10]]
    with _pdf((_page(*strokes), None), (_page(w=148, h=210.5), None), title="兰亭集序") as pdf:
        assert [(p.rect.width, p.rect.height) for p in pdf] == [
            pytest.approx((210 * MM, 297 * MM), abs=0.01),
            pytest.approx((148 * MM, 210.5 * MM), abs=0.01),
        ]
        assert pdf.metadata["title"] == "兰亭集序" and pdf.metadata["creator"] == "InkCraft"
        drawn = pdf[0].get_drawings()
        assert pdf[1].get_drawings() == []

    assert len(drawn) == 2  # the single point is skipped
    for path, pts in zip(drawn, (strokes[0], strokes[2]), strict=True):
        assert path["type"] == "s"
        assert path["color"] == pytest.approx(INK_RGB, abs=0.001)
        assert path["width"] == pytest.approx(0.4 * MM, abs=0.001)
        assert max(path["lineCap"]) == 1 and path["lineJoin"] > 0
        corners = [path["items"][0][1], *(item[2] for item in path["items"])]
        assert [v for c in corners for v in c] == pytest.approx([v * MM for v in pts], abs=0.02)


def test_pdf_underlay_lies_below_the_strokes_and_is_embedded_once(green: Path) -> None:
    sheet = Underlay(green, (20, 30, 100, 50), 0.5)
    stroke = [0, 55, 210, 55]
    with _pdf(*((_page(stroke, index=i), sheet) for i in range(3))) as pdf:
        assert len({img[0] for page in pdf for img in page.get_images()}) == 1
        for page in pdf:
            (placed,) = page.get_image_info()
            assert placed["bbox"] == pytest.approx([v * MM for v in (20, 30, 120, 80)], abs=0.02)
            assert len(page.get_drawings()) == 1
            pix = page.get_pixmap(dpi=254)  # 10 px per mm
            assert pix.pixel(700, 400) == pytest.approx((127, 191, 127), abs=2)  # blended with white
            assert pix.pixel(700, 550) == pytest.approx((0x1B, 0x36, 0x5D), abs=2)
            assert pix.pixel(700, 290) == (255, 255, 255)


def test_unreadable_underlays_are_left_out(tmp_path: Path) -> None:
    broken = tmp_path / "broken.png"
    broken.write_bytes(b"not an image")
    for path in (broken, tmp_path / "missing.png"):
        sheet = Underlay(path, (0, 0, 210, 297), 1.0)
        page = _page([1, 1, 2, 2])
        with _pdf((page, sheet), (page, sheet)) as pdf:
            assert [len(p.get_drawings()) for p in pdf] == [1, 1]
            assert not pdf[0].get_images()
        assert b"<image" not in export_svg(page, sheet, ink=INK, title="t")


def test_svg_geometry_and_title(green: Path) -> None:
    title = 'a<b> & "c"\x0b]]>'
    page = _page([10, 20, 30.126, 20], [5, 5], [1, 2, 3, 4, 5, 6], w=148, h=210.5)
    data = export_svg(page, Underlay(green, (-5, 3.5, 100, 50), 0.35), ink=INK, title=title)
    root = ET.fromstring(data)
    assert (root.get("width"), root.get("height")) == ("148mm", "210.5mm")
    assert root.get("viewBox") == "0 0 148 210.5"
    assert root.findtext(f"{SVG}title") == title.replace("\x0b", "")
    assert [child.tag.removeprefix(SVG) for child in root] == ["title", "rect", "image", "g"]

    image = root.find(f"{SVG}image")
    assert [float(image.get(k)) for k in ("x", "y", "width", "height")] == [-5, 3.5, 100, 50]
    assert image.get("opacity") == "0.35" and image.get("preserveAspectRatio") == "none"

    group = root.find(f"{SVG}g")
    assert group.get("stroke") == INK and group.get("stroke-width") == "0.4"
    points = [[float(v) for v in path.get("d")[1:].split()] for path in group]
    assert points == [[10, 20, 30.13, 20], [1, 2, 3, 4, 5, 6]]


def _pen_page(*pens: int) -> ComposedPage:
    """One stroke per pen index at y = 10, 20, ..., and a single point that is not drawn."""
    page = _page(*([10, 10 * (i + 1), 50, 10 * (i + 1)] for i in range(len(pens))))
    for stroke, pen in zip(page.strokes, pens, strict=True):
        stroke.pen = pen
    page.strokes.insert(1, StrokeItem(id=99, pts=[1, 1], pen=2))
    return page


def _hex(rgb: tuple[float, ...]) -> str:
    return "#" + "".join(f"{round(v * 255):02X}" for v in rgb)


@pytest.mark.parametrize(
    ("pens", "colors", "expected"),
    [
        ((0, 0, 1, 0), ["#112233", "#C62828"], ["#112233", "#112233", "#C62828", "#112233"]),
        # Unknown pens fall back to the ink, like `penColors?.[pen] ?? inkColor` on the canvas
        ((0, 2, -1, 1), ["#112233", "#C62828"], ["#112233", INK, INK, "#C62828"]),
        ((0, 1, 1, 0), [], [INK] * 4),  # single pen
    ],
)
def test_strokes_have_the_colour_of_their_pen(
    pens: tuple[int, ...], colors: list[str], expected: list[str]
) -> None:
    page = _pen_page(*pens)
    data = export_pdf([(page, None)], ink=INK, title="t", pen_colors=colors)
    with fitz.open(stream=data, filetype="pdf") as pdf:
        drawn = pdf[0].get_drawings()
        content = pdf[0].read_contents()
    # Colours change, the writing order does not
    assert [_hex(path["color"]) for path in drawn] == expected
    assert [round(path["rect"].y0 / MM) for path in drawn] == [10, 20, 30, 40]

    root = ET.fromstring(export_svg(page, None, ink=INK, title="t", pen_colors=colors))
    groups = root.findall(f"{SVG}g")
    assert [g.get("stroke") for g in groups for _ in g] == expected
    assert [p.get("d").split()[1] for g in groups for p in g] == ["10.0", "20.0", "30.0", "40.0"]
    runs = 1 + sum(a != b for a, b in zip(expected, expected[1:]))
    assert len(groups) == content.count(b" RG") == runs


def test_blank_page_is_exported() -> None:
    root = ET.fromstring(export_svg(_page(), None, ink=INK, title="t"))
    assert root.find(f"{SVG}g") is None
    with _pdf((_page(), None)) as pdf:
        assert len(pdf) == 1


@pytest.mark.parametrize(
    ("config", "expected"),
    [
        ({"underlay_fit": "fill"}, (3, -2, 200, 300)),
        ({"underlay_fit": "contain"}, (3, 98, 200, 100)),
        ({"underlay_fit": "custom", "underlay_width_mm": 80}, (3, -2, 80, 300)),
    ],
)
def test_background_rect_follows_the_canvas(config: dict, expected: tuple) -> None:
    cfg = PageConfig(underlay_offset_x_mm=3, underlay_offset_y_mm=-2, **config)
    assert background_rect_mm(cfg, 200, 300, (100, 50)) == pytest.approx(expected)


def test_contain_without_a_known_size_fills_the_page() -> None:
    assert background_rect_mm(PageConfig(underlay_fit="contain"), 200, 300, None) == (0, 0, 200, 300)
