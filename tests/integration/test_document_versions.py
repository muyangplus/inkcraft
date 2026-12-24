"""Undoing edits of a manuscript and returning to earlier versions."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
import pytest

from inkcraft.api.app import create_app
from inkcraft.config import Settings


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    with TestClient(create_app(Settings(data_dir=tmp_path / "data", fonts_dir=tmp_path / "fonts"))) as c:
        yield c


@pytest.fixture
def doc(client: TestClient) -> str:
    created = client.post("/api/v1/documents/text", json={"title": "信", "text": "# 信\n\n第一稿"})
    return f"/api/v1/documents/{created.json()['doc_id']}"


def _write(client: TestClient, doc: str, text: str) -> None:
    assert client.put(f"{doc}/markdown", json={"markdown": f"# 信\n\n{text}"}).status_code == 200


def _text(client: TestClient, doc: str) -> str:
    return client.get(f"{doc}/markdown").json()["markdown"].split("\n\n", 1)[1].strip()


def _versions(client: TestClient, doc: str) -> dict[str, Any]:
    return client.get(f"{doc}/versions").json()


def test_nothing_to_undo_before_the_first_edit(client: TestClient, doc: str) -> None:
    listed = _versions(client, doc)
    assert (listed["versions"], listed["can_undo"], listed["can_redo"]) == ([], False, False)
    assert client.post(f"{doc}/undo").json()["changed"] is False
    assert client.post(f"{doc}/redo").json()["changed"] is False
    assert _text(client, doc) == "第一稿"


def test_undo_and_redo_step_by_step(client: TestClient, doc: str) -> None:
    _write(client, doc, "第二稿")
    _write(client, doc, "第三稿")
    seen = []
    for step in ("undo", "undo", "undo", "redo", "redo", "redo"):
        res = client.post(f"{doc}/{step}").json()
        assert res["markdown"] == client.get(f"{doc}/markdown").json()["markdown"]
        seen.append((_text(client, doc), res["changed"]))
    assert seen == [
        ("第二稿", True),
        ("第一稿", True),
        ("第一稿", False),
        ("第二稿", True),
        ("第三稿", True),
        ("第三稿", False),
    ]
    assert [v["action"] for v in _versions(client, doc)["versions"]] == ["markdown", "markdown", "original"]


def test_saving_without_a_change_adds_no_version(client: TestClient, doc: str) -> None:
    _write(client, doc, "第二稿")
    _write(client, doc, "第二稿")
    assert len(_versions(client, doc)["versions"]) == 2


def test_an_edit_after_undoing_keeps_the_undone_version(client: TestClient, doc: str) -> None:
    _write(client, doc, "写坏了")
    client.post(f"{doc}/undo")
    _write(client, doc, "另写一稿")
    listed = _versions(client, doc)
    assert listed["can_redo"] is False
    undone = listed["versions"][1]["version_id"]
    assert client.post(f"{doc}/versions/{undone}/restore").json()["changed"] is True
    assert _text(client, doc) == "写坏了"


def test_restoring_can_be_undone(client: TestClient, doc: str) -> None:
    _write(client, doc, "第二稿")
    _write(client, doc, "")  # everything deleted by mistake
    first = _versions(client, doc)["versions"][-1]
    diff = client.get(f"{doc}/versions/{first['version_id']}").json()["diff"]
    assert [p["text"].strip() for p in diff if p["kind"] == "added"] == ["第一稿"]
    client.post(f"{doc}/versions/{first['version_id']}/restore")
    assert _text(client, doc) == "第一稿"
    latest = _versions(client, doc)["versions"][0]
    assert (latest["action"], latest["restored_from"]) == ("restore", first["saved_at"])
    # The same content again is not a change
    assert client.post(f"{doc}/versions/{first['version_id']}/restore").json()["changed"] is False
    client.post(f"{doc}/undo")
    assert client.get(f"{doc}/markdown").json()["markdown"].strip() == "# 信"


def test_every_way_of_editing_is_recorded(client: TestClient, doc: str) -> None:
    blocks = client.get(f"{doc}/blocks").json()["blocks"]
    client.patch(f"{doc}/blocks/{blocks[1]['block_id']}", json={"inlines": [{"t": "text", "text": "改一处"}]})
    client.put(f"{doc}/blocks", json={"blocks": blocks[:1]})
    assert [v["action"] for v in _versions(client, doc)["versions"]] == ["blocks", "object", "original"]
    client.post(f"{doc}/undo")
    assert _text(client, doc) == "改一处"


def test_a_new_name_survives_undoing(client: TestClient, doc: str) -> None:
    _write(client, doc, "第二稿")
    client.patch(doc, json={"filename": "家书"})
    client.post(f"{doc}/undo")
    detail = client.get(doc).json()
    assert detail["source"]["filename"] == "家书"
    assert detail["source"]["sha256"] == client.get(f"{doc}/markdown").json()["sha256"]


def test_undo_changes_what_is_laid_out(client: TestClient, doc: str) -> None:
    def layout_id() -> str:
        doc_id = doc.rsplit("/", 1)[1]
        return client.post("/api/v1/layouts", json={"doc_id": doc_id}).json()["layout_id"]

    before = layout_id()
    _write(client, doc, "第二稿")
    second = layout_id()
    client.post(f"{doc}/undo")
    assert second not in (before, layout_id())


def test_unknown_versions_and_documents(client: TestClient, doc: str) -> None:
    _write(client, doc, "第二稿")
    for path in (f"{doc}/versions/nope", "/api/v1/documents/doc_none/versions"):
        assert client.get(path).status_code == 404
    assert client.post(f"{doc}/versions/nope/restore").status_code == 404
    assert _text(client, doc) == "第二稿"


def test_deleting_a_document_deletes_its_versions(client: TestClient, doc: str, tmp_path: Path) -> None:
    _write(client, doc, "第二稿")
    folder = tmp_path / "data" / "documents" / doc.rsplit("/", 1)[1]
    assert (folder / "versions" / "index.json").is_file()
    client.delete(doc)
    assert not folder.exists()


def test_a_title_can_be_left_out_of_the_text(client: TestClient) -> None:
    body = {"title": "照片", "text": "正文", "title_as_heading": False}
    created = client.post("/api/v1/documents/text", json=body).json()
    assert created["source"]["filename"] == "照片.txt"
    assert client.get(f"/api/v1/documents/{created['doc_id']}/markdown").json()["markdown"].strip() == "正文"
