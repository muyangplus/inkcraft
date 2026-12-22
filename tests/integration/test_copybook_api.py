from __future__ import annotations

import base64
from pathlib import Path
import time
from typing import Any, Iterator

from fastapi.testclient import TestClient
import pymupdf
import pytest

from inkcraft.api.app import create_app
from inkcraft.config import Settings
from supplement_helpers import make_font

ROOT = Path(__file__).resolve().parents[2]
API = "/api/v1"


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    make_font(tmp_path / "fonts" / "mine.hwfont", "永和九年")
    settings = Settings(root_dir=ROOT, fonts_dir=tmp_path / "fonts", data_dir=tmp_path / "data",
                        frontend_dist_dir=tmp_path / "none", mock_speed_multiplier=200.0)  # fmt: skip
    with TestClient(create_app(settings)) as c:
        yield c


def _post(client: TestClient, what: str, **body: Any) -> Any:
    return client.post(f"{API}/copybooks/{what}", json={"writer_id": "w1", "text": "永国", **body})


def test_preview_and_pdf(client: TestClient) -> None:
    text = "永国和九" * 60
    preview = _post(client, "preview", text=text, mode="copy", cell_mm=20, page_index=99).json()
    assert (preview["cols"], preview["rows"], preview["page_count"], preview["page_index"]) == (9, 13, 3, 2)
    assert preview["missing"] == [{"char": "国", "count": 60}]
    assert base64.b64decode(preview["image"].split(",")[1]).startswith(b"\x89PNG")

    pdf = _post(client, "pdf", text=text, mode="copy", cell_mm=20)
    assert pdf.headers["content-type"] == "application/pdf"
    with pymupdf.open(stream=pdf.content) as doc:
        assert doc.page_count == 3


def test_machine_writes_a_copybook(client: TestClient) -> None:
    r = _post(client, "layout", with_grid=True)
    assert r.status_code == 200, r.text
    layout_id = r.json()["layout_id"]
    layout = client.get(f"{API}/layouts/{layout_id}").json()
    assert [m["char"] for m in layout["pages"][0]["missing_glyphs"]] == ["国"]
    missing = client.get(f"{API}/font-supplements/missing", params={"writer_id": "w1", "layout_id": layout_id})
    assert [m["char"] for m in missing.json()["missing"]] == ["国"]

    assert client.post(f"{API}/machine/connect", json={"port": "mock"}).status_code == 200
    r = client.post(f"{API}/jobs", json={"layout_id": layout_id})
    assert r.status_code == 201, r.text
    deadline = time.monotonic() + 60
    while (job := client.get(f"{API}/jobs/{r.json()['job_id']}").json())["job_state"] != "COMPLETED":
        assert time.monotonic() < deadline, job
        time.sleep(0.05)

    # The history knows it as a copybook, and can set it up again without a document
    (item,) = client.get(f"{API}/jobs").json()["jobs"]
    assert (item["document_name"], item["rewrite_blocker"]) == ("字帖", None)
    again = client.get(f"{API}/jobs/{item['job_id']}/rewrite").json()
    assert (again["layout_id"], again["doc_id"], again["source_changed"]) == (layout_id, None, False)


@pytest.mark.parametrize(
    ("what", "body", "status", "code"),
    [
        ("preview", {"writer_id": "nobody"}, 404, "WRITER_NOT_FOUND"),
        ("preview", {"text": " "}, 422, "INVALID_COPYBOOK"),
        ("pdf", {"text": "永\n" * 5000, "mode": "copy"}, 422, "INVALID_COPYBOOK"),
        ("layout", {"text": "国"}, 422, "INVALID_COPYBOOK"),
        ("preview", {"cell_mm": 1}, 422, None),
    ],
)
def test_bad_requests(client: TestClient, what: str, body: dict[str, Any], status: int, code: str | None) -> None:
    r = _post(client, what, **body)
    assert r.status_code == status
    if code:
        assert r.json()["error"]["code"] == code
