"""Download of composed layouts as PDF and SVG."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from urllib.parse import unquote
import xml.etree.ElementTree as ET

import fitz
from fastapi.testclient import TestClient
from PIL import Image
import pytest

from inkcraft.api.app import create_app
from inkcraft.api.schemas import ComposedPage, LayoutConfig, StrokeItem
from inkcraft.api.state import AppContext
from inkcraft.config import Settings
from inkcraft.docparse.docir import DocPageInfo

SVG = "{http://www.w3.org/2000/svg}"


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    with TestClient(create_app(Settings(data_dir=tmp_path / "data", fonts_dir=tmp_path / "fonts"))) as c:
        yield c


def _ctx(client: TestClient) -> AppContext:
    return client.app.state.ctx  # type: ignore[attr-defined]


def _document(client: TestClient, title: str) -> str:
    return client.post("/api/v1/documents/text", json={"title": title, "text": "正文"}).json()["doc_id"]


def _layout(client: TestClient, doc_id: str, config: LayoutConfig | None = None, **page: object) -> str:
    """Two saved pages, each with one stroke."""
    pages = [
        ComposedPage(
            page_index=i,
            width_mm=100,
            height_mm=150,
            strokes=[StrokeItem(id=0, block_id="b", kind="text", pts=[10, 10 + i, 20, 10 + i])],
            **page,  # type: ignore[arg-type]
        )
        for i in range(2)
    ]
    layout_id = f"ly_{doc_id}"
    _ctx(client).save_layout_pages(
        layout_id=layout_id,
        doc_id=doc_id,
        writer_id="builtin",
        cache_key=layout_id,
        config=config or LayoutConfig(),
        pages=pages,
    )
    return layout_id


def _export(client: TestClient, layout_id: str, **params: object):
    return client.get(f"/api/v1/layouts/{layout_id}/export", params=params)


def _filename(response) -> str:
    return unquote(response.headers["content-disposition"].split("filename*=UTF-8''")[1])


def _svg_image(response) -> ET.Element | None:
    assert response.status_code == 200, response.text
    return ET.fromstring(response.content).find(f"{SVG}image")


def _image_rect(image: ET.Element | None) -> list[float]:
    assert image is not None
    return [float(image.get(k, "nan")) for k in ("x", "y", "width", "height")]


def test_exports_all_pages_or_one(client: TestClient) -> None:
    layout = _layout(client, _document(client, "第1.2节 兰亭集序"))

    everything = _export(client, layout, format="pdf")
    assert everything.status_code == 200, everything.text
    assert everything.headers["content-type"] == "application/pdf"
    assert _filename(everything) == "第1.2节 兰亭集序.pdf"
    with fitz.open(stream=everything.content, filetype="pdf") as pdf:
        assert len(pdf) == 2

    second = _export(client, layout, format="pdf", page_index=1, ink="#ff0000")
    assert _filename(second) == "第1.2节 兰亭集序_第2页.pdf"
    with fitz.open(stream=second.content, filetype="pdf") as pdf:
        assert len(pdf) == 1
        (stroke,) = pdf[0].get_drawings()
        assert stroke["color"] == (1, 0, 0)
        assert stroke["rect"].y0 == pytest.approx(11 * 72 / 25.4, abs=0.02)

    svg = _export(client, layout, format="svg")
    assert svg.headers["content-type"].startswith("image/svg+xml")
    assert _filename(svg) == "第1.2节 兰亭集序_第1页.svg"
    assert ET.fromstring(svg.content).find(f"{SVG}g/{SVG}path").get("d") == "M10.0 10.0 20.0 10.0"


def test_file_name_without_extension_or_document(client: TestClient) -> None:
    doc = _document(client, "家书")
    layout = _layout(client, doc)
    assert client.patch(f"/api/v1/documents/{doc}", json={"filename": "家书.docx"}).status_code == 200
    assert _filename(_export(client, layout, format="pdf")) == "家书.pdf"
    orphan = _layout(client, "doc_gone")
    assert _filename(_export(client, orphan, format="pdf")) == f"{orphan}.pdf"


def test_rejected_requests(client: TestClient) -> None:
    layout = _layout(client, _document(client, "t"))
    missing = _export(client, "ly_missing", format="pdf")
    assert (missing.status_code, missing.json()["error"]["code"]) == (404, "LAYOUT_NOT_FOUND")
    for fmt in ("pdf", "svg"):
        page = _export(client, layout, format=fmt, page_index=2)
        assert (page.status_code, page.json()["error"]["code"]) == (404, "PAGE_NOT_FOUND")
    for bad in ("red", "#12345", "#1234567", "#12345g", '#123456"/>', "#123456\n"):
        assert _export(client, layout, format="svg", ink=bad).status_code == 422
    assert _export(client, layout, format="png").status_code == 422
    assert _export(client, layout, format="pdf", page_index=-1).status_code == 422


def test_background_underlay(client: TestClient) -> None:
    config = LayoutConfig()
    config.page.underlay_fit = "contain"
    layout = _layout(client, _document(client, "t"), config, background_id="bg_grid_5mm", background_opacity=0.6)
    assert _svg_image(_export(client, layout, format="svg")) is None  # off unless asked for
    image = _svg_image(_export(client, layout, format="svg", underlay=True))
    # An A4 sheet centred on 100 x 150 mm
    assert _image_rect(image) == pytest.approx([0, (150 - 297 / 2.1) / 2, 100, 297 / 2.1], abs=0.01)
    assert image.get("opacity") == "0.6"
    with fitz.open(
        stream=_export(client, layout, format="pdf", underlay=True).content, filetype="pdf"
    ) as pdf:
        assert all(page.get_images() for page in pdf)


@pytest.mark.parametrize("background_id", ["bg_u_deleted", "../../secret"])
def test_missing_background_is_left_out(client: TestClient, background_id: str) -> None:
    layout = _layout(client, _document(client, "t"), background_id=background_id)
    assert _svg_image(_export(client, layout, format="svg", underlay=True)) is None
    assert _export(client, layout, format="pdf", underlay=True).status_code == 200


def test_overlay_mode_uses_the_page_images_of_the_document(client: TestClient) -> None:
    config = LayoutConfig(mode="overlay")
    config.overlay.underlay_opacity = 0.25
    config.page.underlay_offset_x_mm = 9  # applies to background sheets only
    doc_id = _document(client, "t")
    layout = _layout(client, doc_id, config, background_id="bg_grid_5mm")
    image = _svg_image(_export(client, layout, format="svg", underlay=True))
    assert image is not None and image.get("opacity") == "0.72"  # no page images: the background

    ctx = _ctx(client)
    doc = ctx.load_docir(doc_id)
    doc.pages = [DocPageInfo(page_index=i, image=f"pages/{i}.png") for i in range(2)]
    ctx.save_docir(doc)
    folder = ctx.doc_dir(doc_id) / "pages"
    folder.mkdir(exist_ok=True)
    Image.new("RGB", (10, 15), "gray").save(folder / "0.png")
    image = _svg_image(_export(client, layout, format="svg", underlay=True))
    assert _image_rect(image) == [0, 0, 100, 150]
    assert image.get("opacity") == "0.25"
    # The second page image is missing; the canvas shows no underlay there either
    assert _svg_image(_export(client, layout, format="svg", page_index=1, underlay=True)) is None
