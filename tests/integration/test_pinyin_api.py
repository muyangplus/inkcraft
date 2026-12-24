"""Reading and changing the pinyin of a document."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
import pytest

from inkcraft.api.app import create_app
from inkcraft.config import Settings

ROOT = Path(__file__).resolve().parents[2]
API = "/api/v1"


@pytest.fixture()
def client(tmp_path: Path) -> Iterator[TestClient]:
    settings = Settings(
        root_dir=ROOT,
        fonts_dir=ROOT / "fonts",
        data_dir=tmp_path / "data",
        frontend_dist_dir=tmp_path / "no_dist",
    )
    with TestClient(create_app(settings)) as c:
        yield c


def _create(client: TestClient, text: str) -> str:
    r = client.post(f"{API}/documents/text", json={"title": "", "text": text})
    assert r.status_code == 201, r.text
    return r.json()["doc_id"]


def _chars(client: TestClient, doc_id: str) -> list[tuple[str, dict[str, Any]]]:
    r = client.get(f"{API}/documents/{doc_id}/pinyin")
    assert r.status_code == 200
    return [(b["block_id"], c) for b in r.json()["blocks"] for c in b["chars"]]


def _set(client: TestClient, doc_id: str, block_id: str, char: dict[str, Any], pinyin: str | None) -> Any:
    at = {k: char[k] for k in ("char", "inline_index", "char_index")}
    return client.patch(f"{API}/documents/{doc_id}/pinyin", json={"block_id": block_id, **at, "pinyin": pinyin})


def test_a_polyphonic_character_can_be_corrected_and_reset(client: TestClient) -> None:
    doc_id = _create(client, "# 山水\n\n一行字 $x$\n\n| 行 | 走 |\n| --- | --- |\n| 行 | 走 |")
    chars = _chars(client, doc_id)
    assert "".join(c["char"] for _, c in chars) == "山水一行字 公式"  # nothing from the table
    block_id, line = chars[3]
    assert {"háng", "xíng"} <= set(line["options"]) and not line["fixed"]
    assert line["polyphonic"] and not chars[0][1]["polyphonic"]
    assert chars[5][1]["pinyin"] == ""
    automatic = line["pinyin"]

    r = _set(client, doc_id, block_id, line, "heng2")
    assert r.status_code == 200, r.text
    assert "<ruby>行<rt>héng</rt></ruby>" in r.json()["markdown"]
    changed = _chars(client, doc_id)[3][1]
    assert (changed["pinyin"], changed["fixed"], changed["char"]) == ("héng", True, "行")

    # The position from before the change now belongs to other text.
    assert _set(client, doc_id, block_id, line, "háng").json()["error"]["code"] == "DOCUMENT_CHANGED"
    assert _set(client, doc_id, block_id, changed, "行").json()["error"]["code"] == "INVALID_PINYIN"
    assert _set(client, doc_id, "none", changed, "háng").status_code == 404

    assert _set(client, doc_id, block_id, changed, None).status_code == 200
    assert _chars(client, doc_id)[3][1] == {**line, "pinyin": automatic}

    assert client.post(f"{API}/documents/{doc_id}/undo").status_code == 200
    assert _chars(client, doc_id)[3][1]["pinyin"] == "héng"


def test_unknown_document(client: TestClient) -> None:
    assert client.get(f"{API}/documents/none/pinyin").status_code == 404
