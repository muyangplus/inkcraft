"""Requests that take long must not hold up the E-Stop or overwrite newer edits."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
import threading

from fastapi.testclient import TestClient
import pytest

from inkcraft.api.app import create_app
from inkcraft.api.routes import health, layouts
from inkcraft.api.schemas import ComposedPage, LayoutConfig
from inkcraft.config import Settings
from inkcraft.docparse import formula_ocr, preview


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    with TestClient(create_app(Settings(data_dir=tmp_path / "data", fonts_dir=tmp_path / "fonts"))) as c:
        yield c


class _Gate:
    """Stands in for slow work: reports that it runs, then waits to be let through."""

    def __init__(self, result: object) -> None:
        self.result = result
        self.running = threading.Event()
        self.release = threading.Event()

    def __call__(self, *_args: object, **_kwargs: object) -> object:
        self.running.set()
        assert self.release.wait(20), "blocked: other requests could not be served"
        return self.result


def test_estop_is_served_while_a_preview_is_rendered(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    gate = _Gate(None)
    render = preview.create_import_preview
    monkeypatch.setattr(preview, "create_import_preview", lambda *a: (gate(), render(*a))[1])
    results = []
    upload = threading.Thread(
        target=lambda: results.append(
            client.post("/api/v1/documents/preview", files={"file": ("a.txt", "正文".encode())})
        )
    )
    upload.start()
    assert gate.running.wait(20)
    assert client.post("/api/v1/machine/estop").status_code == 200
    assert not results
    gate.release.set()
    upload.join(20)
    assert results[0].status_code == 200


def test_estop_is_served_while_the_gpu_is_queried(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    gate = _Gate({"available": False, "name": None, "vram_free_mb": None})
    monkeypatch.setattr(health, "_probe_gpu", gate)
    results = []
    query = threading.Thread(target=lambda: results.append(client.get("/api/v1/health")))
    query.start()
    assert gate.running.wait(20)
    assert client.post("/api/v1/machine/estop").status_code == 200
    assert not results
    gate.release.set()
    query.join(20)
    assert results[0].status_code == 200


def test_estop_is_served_while_a_layout_is_exported(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    page = ComposedPage(page_index=0, width_mm=100, height_mm=150)
    client.app.state.ctx.save_layout_pages(  # type: ignore[attr-defined]
        layout_id="ly_t", doc_id="doc_t", writer_id="builtin", cache_key="t", config=LayoutConfig(), pages=[page]
    )
    gate = _Gate(b"%PDF")
    monkeypatch.setattr(layouts, "export_pdf", gate)
    results = []
    export = threading.Thread(
        target=lambda: results.append(client.get("/api/v1/layouts/ly_t/export", params={"format": "pdf"}))
    )
    export.start()
    assert gate.running.wait(20)
    assert client.post("/api/v1/machine/estop").status_code == 200
    assert not results
    gate.release.set()
    export.join(20)
    assert results[0].content == b"%PDF"


def test_formula_recognition_keeps_edits_made_meanwhile(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    doc_id = client.post("/api/v1/documents/text", json={"title": "t", "text": "第一段\n\n第二段"}).json()["doc_id"]
    ctx = client.app.state.ctx  # type: ignore[attr-defined]
    doc = ctx.load_docir(doc_id)
    formula, other = doc.blocks[0].block_id, doc.blocks[-1].block_id
    assets = ctx.doc_dir(doc_id) / "assets"
    assets.mkdir(exist_ok=True)
    (assets / "f.png").write_bytes(b"png")
    doc.blocks[0].asset_name = "f.png"
    ctx.save_docir(doc)

    gate = _Gate(("x^2", "test"))
    monkeypatch.setattr(formula_ocr, "recognize_formula_image", gate)
    results = []
    recognize = threading.Thread(
        target=lambda: results.append(
            client.post(f"/api/v1/documents/{doc_id}/blocks/{formula}/recognize-formula")
        )
    )
    recognize.start()
    assert gate.running.wait(20)
    edit = client.patch(f"/api/v1/documents/{doc_id}/blocks/{other}", json={"alt_text": "新内容"})
    assert edit.status_code == 200
    gate.release.set()
    recognize.join(20)

    assert results[0].status_code == 200
    blocks = {b.block_id: b for b in ctx.load_docir(doc_id).blocks}
    assert blocks[formula].latex == "x^2"
    assert blocks[other].alt_text == "新内容"


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("GET", "", None),
        ("GET", "/blocks", None),
        ("GET", "/markdown", None),
        ("PUT", "/markdown", {"markdown": "新"}),
        ("PUT", "/blocks", {"blocks": []}),
        ("PATCH", "", {"filename": "新名称"}),
        ("POST", "/blocks/apply-image-style", {"image_render_mode": "outline"}),
    ],
)
def test_estop_is_served_while_a_long_document_is_processed(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, method: str, path: str, body: object
) -> None:
    url = f"/api/v1/documents/{client.post('/api/v1/documents/text', json={'title': 't', 'text': '正文'}).json()['doc_id']}{path}"
    ctx = client.app.state.ctx  # type: ignore[attr-defined]
    load, gate = ctx.load_docir, _Gate(None)
    monkeypatch.setattr(ctx, "load_docir", lambda doc_id: (gate(), load(doc_id))[1])
    results = []
    request = threading.Thread(target=lambda: results.append(client.request(method, url, json=body)))
    request.start()
    assert gate.running.wait(20)
    assert client.post("/api/v1/machine/estop").status_code == 200
    assert not results
    gate.release.set()
    request.join(20)
    assert results[0].status_code == 200, results[0].text


def test_edits_that_arrive_together_are_all_kept(client: TestClient) -> None:
    text = "\n\n".join(f"第 {i} 段" for i in range(12))
    doc_id = client.post("/api/v1/documents/text", json={"title": "t", "text": text}).json()["doc_id"]
    ctx = client.app.state.ctx  # type: ignore[attr-defined]
    ids = [b.block_id for b in ctx.load_docir(doc_id).blocks]
    edits = [
        threading.Thread(
            target=client.patch,
            args=(f"/api/v1/documents/{doc_id}/blocks/{block_id}",),
            kwargs={"json": {"alt_text": block_id}},
        )
        for block_id in ids
    ]
    for t in edits:
        t.start()
    for t in edits:
        t.join(20)
    assert [b.alt_text for b in ctx.load_docir(doc_id).blocks] == ids
