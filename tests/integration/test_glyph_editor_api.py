"""Adjusting single variants through the REST API, next to supplements and whole-font undo."""

from __future__ import annotations

from pathlib import Path
import time
from typing import Any, Iterator

from fastapi.testclient import TestClient
import numpy as np
import pytest

from hwbuilder.qc_export import VariantCandidate
from inkcraft.api.app import create_app
from inkcraft.api.routes.font_supplement import merge_into_font
from inkcraft.config import Settings
from supplement_helpers import dump, make_font

ROOT = Path(__file__).resolve().parents[2]
API = "/api/v1"
DEMO = "11111111-1111-4111-8111-111111111101"
NEW = [[10, 20, 990, 30], [500, 0, 480, 500, 500, 1000]]
OTHER = [[1, 2, 300, 400]]


def _app(tmp: Path) -> TestClient:
    return TestClient(create_app(Settings(
        root_dir=ROOT, fonts_dir=tmp / "fonts", data_dir=tmp / "data", frontend_dist_dir=tmp / "none",
        mock_speed_multiplier=200.0,
    )))  # fmt: skip


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    make_font(tmp_path / "fonts" / "mine.hwfont")
    with _app(tmp_path) as c:
        c.post(f"{API}/writers/active", json={"writer_id": "w1"})
        yield c


def _variant(client: TestClient, ch: str, no: int = 0, writer_id: str = "w1") -> dict[str, Any]:
    return client.get(f"{API}/writers/{writer_id}/glyphs/{ch}").json()["variants"][no]


def _save(client: TestClient, v: dict[str, Any], strokes: Any, writer_id: str = "w1", **body: Any) -> Any:
    body = {"strokes": strokes, "base_revision": v["revision"], **body}
    return client.put(f"{API}/writers/{writer_id}/variants/{v['variant_id']}", json=body)


def _undo(client: TestClient, v: dict[str, Any], writer_id: str = "w1") -> Any:
    url = f"{API}/writers/{writer_id}/variants/{v['variant_id']}/restore"
    return client.post(url, json={"base_revision": v["revision"]})


def _error(resp: Any) -> tuple[int, str]:
    return resp.status_code, resp.json()["error"]["code"]


def _merge(client: TestClient, chars: str, kind: str = "autofill") -> str:
    """What filling in characters does at the end, without training."""
    ctx = client.app.state.ctx
    base = ctx.writers.get("w1")
    stroke = np.array([[100, 100], [500, 500], [900, 200]])
    _, record = merge_into_font(
        ctx, base_path=base.path, base_meta=base.meta, target_id="w1", source_writer_id="w1",
        work_dir=ctx.settings.DATA_DIR, kind=kind,
        char_variants={ch: [VariantCandidate([stroke], source="generated", quality=0.9)] for ch in chars},
    )  # fmt: skip
    return record["merge_id"]


def _restore_font(client: TestClient, merge_id: str, **params: Any) -> Any:
    return client.post(f"{API}/font-supplements/merges/{merge_id}/restore", params=params)


def test_save_and_undo_survive_a_restart(client: TestClient, tmp_path: Path) -> None:
    font = tmp_path / "fonts" / "mine.hwfont"
    before = dump(font)
    v = _variant(client, "和", 1)
    assert not v["edited"]
    saved = _save(client, v, NEW)
    assert saved.status_code == 200, saved.text
    now = saved.json()["variant"]
    assert (now["strokes"], now["source"], now["edited"]) == (NEW, "manual", True)
    assert now == _variant(client, "和", 1)
    assert _save(client, now, OTHER).status_code == 200

    after = dump(font)
    assert [r for r in after["variants"] if r[0] != v["variant_id"]] == [
        r for r in before["variants"] if r[0] != v["variant_id"]
    ]
    assert {t: r for t, r in after.items() if t != "variants"} == {t: r for t, r in before.items() if t != "variants"}
    shown = client.get(f"{API}/writers/w1/glyphs", params={"show": "edited"}).json()
    assert [g["char"] for g in shown["glyphs"]] == ["和"] and shown["edited_total"] == 1

    with _app(tmp_path) as again:
        back = _undo(again, _variant(again, "和", 1))
        assert back.status_code == 200 and back.json()["variant"] == v
        assert dump(font) == before
        assert _error(_undo(again, v)) == (409, "NOT_EDITED")


def test_the_second_of_two_windows_gets_a_conflict(client: TestClient) -> None:
    v = _variant(client, "永")
    first = _save(client, v, NEW).json()["variant"]
    assert _error(_save(client, v, OTHER)) == (409, "GLYPH_CONFLICT")
    assert _error(_undo(client, v)) == (409, "GLYPH_CONFLICT")
    assert _variant(client, "永")["strokes"] == NEW
    assert _save(client, first, OTHER).status_code == 200


@pytest.mark.parametrize(
    "strokes",
    [[], [[]], [[5, 5]], [[0, 0, 1001, 5]], [[-1, 0, 5, 5]], [[0, 0, 5]], [[0, 0, 10**30, 5]], [[7, 7, 7, 7]],
     [[0, 0, 9, 9]] * 65, [[5, 6] * 121]],
)  # fmt: skip
def test_invalid_strokes_change_nothing(client: TestClient, tmp_path: Path, strokes: Any) -> None:
    font = tmp_path / "fonts" / "mine.hwfont"
    raw = font.read_bytes()
    assert _error(_save(client, _variant(client, "永"), strokes)) == (422, "INVALID_STROKES")
    assert font.read_bytes() == raw


def test_other_refusals_change_nothing(client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    font = tmp_path / "fonts" / "mine.hwfont"
    raw, v = font.read_bytes(), _variant(client, "永")
    assert _save(client, v, [[1.5, 2, 3, 4]]).status_code == 422
    assert _error(_save(client, {**v, "variant_id": 999}, NEW)) == (404, "VARIANT_NOT_FOUND")
    assert _error(_save(client, v, NEW, writer_id="nobody")) == (404, "WRITER_NOT_FOUND")
    assert _save(client, v, v["strokes"]).json()["variant"] == v  # nothing to save

    monkeypatch.setattr("inkcraft.api.routes.glyph_editor._WAIT_S", 0.01)
    with client.app.state.ctx.supplements.busy:
        assert _error(_save(client, v, NEW)) == (409, "SUPPLEMENT_BUSY")
    monkeypatch.setattr(client.app.state.ctx.writers, "replace_file", lambda *_: (_ for _ in ()).throw(ValueError("x")))
    assert _save(client, v, NEW).status_code >= 400
    assert font.read_bytes() == raw
    assert not list((tmp_path / "data").glob("glyph_edit_*"))


def test_saving_makes_a_new_layout_and_announces_it(client: TestClient) -> None:
    ctx = client.app.state.ctx
    seen: list[tuple[str, Any]] = []
    publish = ctx.event_bus.publish
    ctx.event_bus.publish = lambda kind, data: (seen.append((kind, data)), publish(kind, data))
    sha = ctx.writers.get("w1").meta.content_sha256  # part of the key of cached layouts
    _save(client, _variant(client, "永"), NEW)
    assert ("writer.changed", {"writer_id": "w1", "content_changed": True}) in seen
    assert ctx.writers.get("w1").meta.content_sha256 != sha


def test_layouts_that_mix_in_the_font_are_made_again(client: TestClient, tmp_path: Path) -> None:
    make_font(tmp_path / "fonts" / "second.hwfont", writer_id="w2", writer_name="李四")
    client.app.state.ctx.writers.rescan()
    doc_id = client.post(f"{API}/documents/text", json={"title": "t", "text": "永和九年"}).json()["doc_id"]

    def layout(mix: list[dict[str, Any]]) -> str:
        body = {"doc_id": doc_id, "writer_id": "w1", "config": {"writer_mix": mix}}
        created = client.post(f"{API}/layouts", json=body).json()
        deadline = time.monotonic() + 30.0
        while client.get(f"{API}/layouts/{created['layout_id']}").status_code != 200:
            assert time.monotonic() < deadline, "timed out"
            time.sleep(0.02)
        return created["layout_id"]

    mixed, unused = [{"writer_id": "w2", "weight": 1.0}], [{"writer_id": "w2", "weight": 0.0}]
    before = layout(mixed), layout(unused)
    assert (layout(mixed), layout(unused)) == before
    assert _save(client, _variant(client, "永", 0, "w2"), NEW, "w2").status_code == 200
    assert layout(mixed) != before[0], "the old strokes would be shown and written"
    assert layout(unused) == before[1]


def test_demo_fonts_are_copied_first(tmp_path: Path) -> None:
    demo = make_font(tmp_path / "fonts" / "demo.hwfont", writer_id=DEMO, builder="generate_demo_writers 1.0")
    raw = demo.read_bytes()
    with _app(tmp_path) as client:
        assert _error(_save(client, _variant(client, "永", 0, DEMO), NEW, DEMO)) == (409, "DEMO_FONT")
        copy = client.post(f"{API}/writers/{DEMO}/editable-copy").json()
        assert copy["writer_id"] != DEMO
        assert client.post(f"{API}/writers/{DEMO}/editable-copy").json() == copy
        assert client.get(f"{API}/writers").json()["active_writer_id"] == copy["writer_id"]
        v = _variant(client, "永", 0, copy["writer_id"])
        assert _save(client, v, NEW, copy["writer_id"]).status_code == 200
        assert client.get(f"{API}/font-supplements").json()["restorable"] == []
        # Characters filled in later go to the same copy
        assert client.app.state.ctx.supplements.target_writer(DEMO) == copy["writer_id"]
    assert demo.read_bytes() == raw


def test_undoing_a_supplement_keeps_adjustments_of_older_characters(client: TestClient, tmp_path: Path) -> None:
    font = tmp_path / "fonts" / "mine.hwfont"
    before = dump(font)
    first = _merge(client, "正")
    second = _merge(client, "果")
    v = _variant(client, "永")
    assert _save(client, v, NEW).status_code == 200

    assert _restore_font(client, second).status_code == 200
    assert _variant(client, "永")["strokes"] == NEW and _variant(client, "永")["edited"]
    assert _restore_font(client, first).status_code == 200
    assert {g["char"] for g in client.get(f"{API}/writers/w1/glyphs").json()["glyphs"]} == set("永和九年")
    assert _undo(client, _variant(client, "永")).status_code == 200
    assert dump(font) == before


def test_undoing_a_supplement_warns_before_adjustments_are_lost(client: TestClient, tmp_path: Path) -> None:
    font = tmp_path / "fonts" / "mine.hwfont"
    merge = _merge(client, "正果")
    _save(client, _variant(client, "正"), NEW)
    _save(client, _variant(client, "永"), OTHER)
    raw = font.read_bytes()
    refused = _restore_font(client, merge)
    assert _error(refused) == (409, "EDITS_WOULD_BE_LOST")
    assert refused.json()["error"]["details"] == {"chars": ["正"]}
    assert font.read_bytes() == raw
    assert _restore_font(client, merge, discard_edits=True).status_code == 200
    assert _variant(client, "永")["strokes"] == OTHER


def test_adjusted_generated_characters_keep_their_mark(client: TestClient) -> None:
    _merge(client, "正")
    _save(client, _variant(client, "正"), NEW)
    glyph = client.get(f"{API}/writers/w1/glyphs/正").json()
    assert glyph["auto_generated"] and glyph["variants"][0]["edited"]


def test_template(client: TestClient) -> None:
    strokes = client.get(f"{API}/glyph-template", params={"char": "永"}).json()["strokes"]
    assert strokes and all(len(s) >= 4 and 0 <= min(s) and max(s) <= 1000 for s in strokes)
    assert client.get(f"{API}/glyph-template", params={"char": "龘"}).json()["strokes"] == []
