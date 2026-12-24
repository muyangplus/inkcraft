"""Writing characters on a tablet through the REST API: save one by one, build a font, add to it."""

from __future__ import annotations

from pathlib import Path
import time
from typing import Any, Iterator

from fastapi.testclient import TestClient
import numpy as np
import pytest

from hwbuilder.priors import load_builtin_priors
from inkcraft.api.app import create_app
from inkcraft.config import Settings
from supplement_helpers import HANZI, dump, lean, make_written_font

ROOT = Path(__file__).resolve().parents[2]
API = "/api/v1"
DEMO = "11111111-1111-4111-8111-111111111101"
PRIORS = load_builtin_priors()


def _app(tmp: Path) -> TestClient:
    return TestClient(create_app(Settings(
        root_dir=ROOT, fonts_dir=tmp / "fonts", data_dir=tmp / "data", frontend_dist_dir=tmp / "none",
        mock_speed_multiplier=200.0,
    )))  # fmt: skip


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    make_written_font(tmp_path / "fonts" / "mine.hwfont", HANZI[:20])
    with _app(tmp_path) as c:
        yield c


def _start(client: TestClient, **body: Any) -> dict[str, Any]:
    r = client.post(f"{API}/handwriting", json=body)
    assert r.status_code == 200, r.text
    return r.json()["session"]


def _sample(ch: str, seed: int = 1) -> list[list[int]]:
    return [np.rint(s).astype(int).reshape(-1).tolist() for s in lean(PRIORS[ch], np.random.default_rng(seed))]


def _write(client: TestClient, session: dict[str, Any], chars: str) -> None:
    for ch in chars:
        r = client.put(
            f"{API}/handwriting/{session['session_id']}/samples", json={"char": ch, "samples": [_sample(ch)]}
        )
        assert r.status_code == 200, r.text
        assert r.json()["checks"][0]["problem"] is None


def _get(client: TestClient, session: dict[str, Any]) -> dict[str, Any]:
    return client.get(f"{API}/handwriting/{session['session_id']}").json()["session"]


def _finish(client: TestClient, session: dict[str, Any]) -> dict[str, Any]:
    r = client.post(f"{API}/handwriting/{session['session_id']}/finish")
    assert r.status_code == 202, r.text
    deadline = time.monotonic() + 60
    while (task := client.get(f"{API}/tasks/{r.json()['task_id']}").json())["state"] not in ("done", "failed"):
        assert time.monotonic() < deadline, task
        time.sleep(0.05)
    assert task["state"] == "done", task
    return task["result"]


def _error(resp: Any) -> tuple[int, str]:
    return resp.status_code, resp.json()["error"]["code"]


def test_build_a_new_font_and_go_on_writing(client: TestClient, tmp_path: Path) -> None:
    session = _start(client, name="我的字", chars="永 和九永")
    assert session["chars"] == ["永", "和", "九"] and session["writer_id"] is None
    assert _error(client.post(f"{API}/handwriting/{session['session_id']}/finish")) == (422, "NOTHING_WRITTEN")
    _write(client, session, "永和")

    # What was written survives a restart
    with _app(tmp_path) as again:
        assert _get(again, session)["written"] == {"永": 1, "和": 1}
        listed = again.get(f"{API}/handwriting").json()["sessions"]
        assert [(s["char_count"], s["written_count"]) for s in listed] == [(3, 2)]

    done = _finish(client, session)
    assert done["created_writer"] and done["added"] == 2 and done["writer_name"] == "我的字"
    assert client.get(f"{API}/writers").json()["active_writer_id"] == done["writer_id"]
    glyph = client.get(f"{API}/writers/{done['writer_id']}/glyphs/永").json()
    first = glyph["variants"][0]
    assert first["source"] == "scan"
    assert [s[:2] for s in first["strokes"]] == [s[:2] for s in _sample("永")]

    # The next characters go into the same font; the ones it has stay as they are
    now = _get(client, session)
    assert now["writer_id"] == done["writer_id"] and sorted(now["in_font"]) == ["和", "永"]
    _write(client, session, "九")
    more = _finish(client, session)
    assert (more["writer_id"], more["added"], more["created_writer"]) == (done["writer_id"], 1, False)
    assert client.get(f"{API}/writers/{done['writer_id']}/glyphs/永").json() == glyph

    # Undone like any supplement, and added again from what is still stored
    merge = client.get(f"{API}/font-supplements").json()["restorable"][0]
    assert merge["added"] == ["九"]
    client.post(f"{API}/font-supplements/merges/{merge['merge_id']}/restore").raise_for_status()
    assert "九" not in _get(client, session)["in_font"]
    assert _finish(client, session)["added"] == 1


def test_add_to_an_existing_font(client: TestClient, tmp_path: Path) -> None:
    rows = dump(tmp_path / "fonts" / "mine.hwfont")
    session = _start(client, writer_id="w1", chars=HANZI[:3] + "永学")
    assert session["chars"] == ["永", "学"] and session["writer_name"] == "张三"
    _write(client, session, "永学")
    assert _finish(client, session)["writer_id"] == "w1"
    after = dump(tmp_path / "fonts" / "mine.hwfont")
    assert all(row in after["variants"] for row in rows["variants"])
    assert _error(client.post(f"{API}/handwriting", json={"writer_id": "w1", "chars": "永学"})) == (422, "NO_CHARS")


def test_demo_fonts_are_copied(tmp_path: Path) -> None:
    (tmp_path / "fonts").mkdir()
    source = next(p for p in (ROOT / "fonts").glob("*.hwfont") if DEMO.encode() in p.read_bytes())
    demo = tmp_path / "fonts" / source.name
    demo.write_bytes(source.read_bytes())
    with _app(tmp_path) as client:
        options = client.get(f"{API}/font-autofill/options", params={"writer_id": DEMO}).json()
        ch = options["common_missing"][0]
        session = _start(client, writer_id=DEMO, chars=ch)
        body = {"char": ch, "samples": [_sample("永")]}  # any strokes will do
        client.put(f"{API}/handwriting/{session['session_id']}/samples", json=body).raise_for_status()
        done = _finish(client, session)
        assert done["created_writer"] and done["writer_id"] != DEMO
        assert demo.read_bytes() == source.read_bytes()


def test_a_deleted_font_is_made_again(client: TestClient) -> None:
    session = _start(client, name="我的字", chars="永")
    _write(client, session, "永")
    first = _finish(client, session)["writer_id"]
    client.post(f"{API}/writers/active", json={"writer_id": "w1"})
    client.delete(f"{API}/writers/{first}").raise_for_status()
    assert _get(client, session)["writer_id"] is None
    again = _finish(client, session)
    assert again["created_writer"] and again["writer_id"] != first


def test_rewriting_clearing_and_adding_characters(client: TestClient) -> None:
    session = _start(client, name="我的字", chars="永")
    url = f"{API}/handwriting/{session['session_id']}"
    _write(client, session, "永")
    client.put(f"{url}/samples", json={"char": "永", "samples": [_sample("永", 2), _sample("永", 3)]}).raise_for_status()
    assert client.get(f"{url}/samples", params={"char": "永"}).json()["samples"] == [_sample("永", 2), _sample("永", 3)]
    client.put(f"{url}/samples", json={"char": "永", "samples": []}).raise_for_status()
    assert _get(client, session)["written"] == {}
    assert client.post(f"{url}/chars", json={"chars": "永和，"}).json()["session"]["chars"] == ["永", "和", "，"]
    assert _error(client.post(f"{url}/chars", json={"chars": "永"})) == (422, "NO_CHARS")

    tiny = client.put(f"{url}/samples", json={"char": "和", "samples": [[[500, 500, 503, 500]]]}).json()
    assert "太小" in tiny["checks"][0]["problem"]

    assert client.delete(url).json() == {"deleted": True}
    assert _error(client.get(url)) == (404, "HANDWRITING_NOT_FOUND")
    assert client.delete(url).json() == {"deleted": False}


def test_bad_requests(client: TestClient) -> None:
    assert _error(client.post(f"{API}/handwriting", json={"chars": "永"})) == (422, "NAME_REQUIRED")
    assert _error(client.post(f"{API}/handwriting", json={"name": "我", "chars": " "})) == (422, "NO_CHARS")
    assert _error(client.post(f"{API}/handwriting", json={"writer_id": "x", "chars": "永"})) == (404, "WRITER_NOT_FOUND")
    session = _start(client, name="我", preset="quick")
    assert len(session["chars"]) > 60
    url = f"{API}/handwriting/{session['session_id']}/samples"
    assert _error(client.put(url, json={"char": "鑫", "samples": []})) == (422, "CHAR_NOT_LISTED")
    assert _error(client.put(url, json={"char": "永", "samples": [[[1, 2, 3, 4, 5]]]})) == (422, "INVALID_STROKES")
    for bad in ([[[1, 2, 3, 1001]]], [[[1, 2]]], [[]]):
        assert client.put(url, json={"char": "永", "samples": bad}).status_code == 422
    assert client.get(f"{API}/handwriting/..%2Fx").status_code == 404
