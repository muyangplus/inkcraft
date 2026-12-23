"""Download of composed layouts as PDF and SVG."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
import shutil
import threading
import time
from urllib.parse import unquote
import xml.etree.ElementTree as ET

import fitz
from fastapi.testclient import TestClient
from PIL import Image
import pytest

from inkcraft.api.app import create_app
from inkcraft.api.schemas import BatchInfo, ComposedPage, InkConfig, InkPen, LayoutConfig, StrokeItem
from inkcraft.api.state import AppContext
from inkcraft.config import Settings
from inkcraft.docparse.docir import DocPageInfo

ROOT = Path(__file__).resolve().parents[2]
SVG = "{http://www.w3.org/2000/svg}"


@pytest.fixture
def handwriting(tmp_path: Path) -> None:
    """Makes the demo handwriting available; without it only Latin letters have glyphs."""
    (tmp_path / "fonts").mkdir()
    shutil.copy(ROOT / "fonts" / "lin_kaishu.hwfont", tmp_path / "fonts")


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    with TestClient(create_app(Settings(data_dir=tmp_path / "data", fonts_dir=tmp_path / "fonts"))) as c:
        yield c


def _ctx(client: TestClient) -> AppContext:
    return client.app.state.ctx  # type: ignore[attr-defined]


def _document(client: TestClient, title: str) -> str:
    return client.post("/api/v1/documents/text", json={"title": title, "text": "正文"}).json()["doc_id"]


def _layout(
    client: TestClient,
    doc_id: str,
    config: LayoutConfig | None = None,
    batch: BatchInfo | None = None,
    **page: object,
) -> str:
    """Two saved pages, each with one stroke unless ``strokes`` says otherwise."""
    pages = [
        ComposedPage(
            page_index=i,
            width_mm=100,
            height_mm=150,
            **{  # type: ignore[arg-type]
                "strokes": [StrokeItem(id=0, block_id="b", kind="text", pts=[10, 10 + i, 20, 10 + i])],
                **page,
            },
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
        batch=batch,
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


def _colours(client: TestClient, layout_id: str) -> tuple[list[str | None], list[str]]:
    """Stroke colours of the first page as SVG and as PDF, exported with a red ink."""
    svg = _export(client, layout_id, format="svg", ink="#ff0000")
    groups = ET.fromstring(svg.content).findall(f"{SVG}g")
    pdf_file = _export(client, layout_id, format="pdf", ink="#ff0000")
    with fitz.open(stream=pdf_file.content, filetype="pdf") as pdf:
        drawn = pdf[0].get_drawings()
    in_pdf = ["#" + "".join(f"{round(v * 255):02x}" for v in path["color"]) for path in drawn]
    return [g.get("stroke") for g in groups for _ in g], in_pdf


@pytest.mark.parametrize(
    ("enabled", "expected"),
    [(True, ["#1a1a1a", "#2e7d32", "#ff0000"]), (False, ["#ff0000"] * 3)],
)
def test_multi_colour_layouts_use_the_stored_pens(
    client: TestClient, enabled: bool, expected: list[str]
) -> None:
    pens = [InkPen(pen_id="k", color="#1a1a1a"), InkPen(pen_id="g", color="#2e7d32")]
    strokes = [
        StrokeItem(id=i, pts=[10, 10 + i, 20, 10 + i], pen=pen)
        for i, pen in enumerate((0, 1, 5))  # there is no sixth pen
    ]
    config = LayoutConfig(ink=InkConfig(enabled=enabled, pens=pens))
    layout = _layout(client, _document(client, "t"), config, strokes=strokes)
    assert _colours(client, layout) == (expected, expected)


@pytest.mark.usefixtures("handwriting")
def test_vertical_text_keeps_its_place(client: TestClient) -> None:
    """Composed vertical text is exported stroke by stroke where the canvas draws it."""
    doc_id = client.post(
        "/api/v1/documents/text", json={"title": "t", "text": "永和九年永和九年"}
    ).json()["doc_id"]
    config = LayoutConfig()
    config.text.writing_direction = "vertical"
    config.text.ruled.style = "lines"  # preview guides only: not drawn by the machine
    config.text.ruled.draw = False
    composed = client.post(
        "/api/v1/layouts", json={"doc_id": doc_id, "config": config.model_dump(mode="json")}
    ).json()
    deadline = time.monotonic() + 60
    while client.get(f"/api/v1/tasks/{composed['task_id']}").json()["state"] != "done":
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.01)
    layout = composed["layout_id"]
    paths = client.get(f"/api/v1/layouts/{layout}/pages/0/paths", params={"format": "json"}).json()
    canvas = [s["pts"] for s in paths["strokes"] if len(s["pts"]) >= 4]
    xs = [x for pts in canvas for x in pts[0::2]]
    ys = [y for pts in canvas for y in pts[1::2]]
    # One column at the right edge of the page, not a line at the top
    assert min(xs) > 0.75 * paths["width_mm"] and max(ys) - min(ys) > 3 * (max(xs) - min(xs))
    svg = ET.fromstring(_export(client, layout, format="svg").content)
    exported = [[float(v) for v in p.get("d")[1:].split()] for p in svg.iter(f"{SVG}path")]
    assert len(exported) == len(canvas)
    for got, want in zip(exported, canvas, strict=True):
        assert got == pytest.approx(want, abs=0.006)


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


def test_cleaned_layout_says_so_and_an_export_counts_as_use(client: TestClient) -> None:
    layout_id = _layout(client, _document(client, "信"))
    db = _ctx(client).db

    def store(column: str, value: str | None) -> None:
        with db._lock:
            db._conn.execute(f"UPDATE layouts SET {column} = ? WHERE layout_id = ?", (value, layout_id))
            db._conn.commit()

    store("last_used_at", "2020-01-01T00:00:00Z")
    assert _export(client, layout_id, format="svg").status_code == 200
    with db._lock:
        used = db._conn.execute("SELECT last_used_at FROM layouts WHERE layout_id = ?", (layout_id,)).fetchone()
    assert used["last_used_at"] > "2026"

    store("files_state", "removed")
    response = _export(client, layout_id, format="pdf")
    assert response.status_code == 410 and response.json()["error"]["code"] == "LAYOUT_CLEANED"


def test_document_is_read_on_the_document_thread(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """Elsewhere it could be read while an edit is only half written."""
    layout_id = _layout(client, _document(client, "信"))
    ctx = _ctx(client)
    load, threads = ctx.load_docir, []

    def spying(doc_id: str):
        threads.append(threading.current_thread().name)
        return load(doc_id)

    monkeypatch.setattr(ctx, "load_docir", spying)
    assert _export(client, layout_id, format="svg").status_code == 200
    assert len(threads) == 1 and threads[0].startswith("document")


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


def test_name_list_pages_repeat_the_underlay_of_their_template_page(client: TestClient) -> None:
    doc_id = _document(client, "t")
    ctx = _ctx(client)
    doc = ctx.load_docir(doc_id)
    doc.pages = [DocPageInfo(page_index=0, image="pages/0.png")]
    ctx.save_docir(doc)
    folder = ctx.doc_dir(doc_id) / "pages"
    folder.mkdir(exist_ok=True)
    Image.new("RGB", (10, 15), "gray").save(folder / "0.png")
    batch = BatchInfo(source_name="名单.csv", columns={}, records=[], template_pages=[0, 0])
    layout = _layout(client, doc_id, LayoutConfig(mode="overlay"), batch)
    for index in range(2):
        response = _export(client, layout, format="svg", page_index=index, underlay=True)
        assert _image_rect(_svg_image(response)) == [0, 0, 100, 150]
