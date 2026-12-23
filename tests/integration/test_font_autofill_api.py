"""Generating missing characters through the REST API: preview, pick, add, undo, write by hand."""

from __future__ import annotations

from pathlib import Path
import shutil
import time
from typing import Any, Iterator

from fastapi.testclient import TestClient
import pytest

from hwbuilder.sheet_gen import SheetManifest
from inkcraft.api.app import create_app
from inkcraft.config import Settings
from supplement_helpers import HANZI, dump, make_written_font, scan

ROOT = Path(__file__).resolve().parents[2]
API = "/api/v1"
DEMO = "11111111-1111-4111-8111-111111111101"
KNOWN = HANZI[:40]


def _app(tmp: Path) -> TestClient:
    return TestClient(create_app(Settings(
        root_dir=ROOT, fonts_dir=tmp / "fonts", data_dir=tmp / "data", frontend_dist_dir=tmp / "none",
        mock_speed_multiplier=200.0,
    )))  # fmt: skip


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    make_written_font(tmp_path / "fonts" / "mine.hwfont", KNOWN)
    with _app(tmp_path) as c:
        c.post(f"{API}/writers/active", json={"writer_id": "w1"})
        yield c


def _wait(client: TestClient, resp: Any, state: str = "done") -> Any:
    assert resp.status_code in (200, 202), resp.text
    deadline = time.monotonic() + 120
    while (task := client.get(f"{API}/tasks/{resp.json()['task_id']}").json())["state"] not in ("done", "failed"):
        assert time.monotonic() < deadline, task
        time.sleep(0.05)
    assert task["state"] == state, task
    return task.get("result")


def _preview(client: TestClient, chars: str, writer_id: str = "w1") -> dict[str, Any]:
    body = {"writer_id": writer_id, "chars": chars, "ocr_check": "off"}
    made = _wait(client, client.post(f"{API}/font-autofill/previews", json=body))
    return client.get(f"{API}/font-autofill/previews/{made['preview_id']}").json()


def _commit(client: TestClient, preview: dict[str, Any], excluded: str = "") -> Any:
    url = f"{API}/font-autofill/previews/{preview['preview_id']}/commit"
    return client.post(url, json={"excluded": excluded})


def _layout(client: TestClient, doc_id: str) -> dict[str, Any]:
    r = client.post(f"{API}/layouts", json={"doc_id": doc_id, "writer_id": "w1", "config": {}})
    _wait(client, r)
    return client.get(f"{API}/layouts/{r.json()['layout_id']}").json()


def _glyphs(client: TestClient, writer_id: str = "w1", **params: Any) -> dict[str, Any]:
    return client.get(f"{API}/writers/{writer_id}/glyphs", params=params).json()


def _error(resp: Any) -> tuple[int, str]:
    return resp.status_code, resp.json()["error"]["code"]


def test_preview_pick_add_and_undo(client: TestClient, tmp_path: Path) -> None:
    font = tmp_path / "fonts" / "mine.hwfont"
    original, rows = font.read_bytes(), dump(font)
    doc = client.post(f"{API}/documents/text", json={"title": "永", "text": "永正果"}).json()
    first = _layout(client, doc["doc_id"])

    options = client.get(f"{API}/font-autofill/options", params={"writer_id": "w1"}).json()
    assert "正" in options["common_missing"] and "永" not in options["common_missing"]

    preview = _preview(client, "永正 果结龘，")
    assert font.read_bytes() == original  # a preview changes nothing
    assert preview["training"]["learned"] and preview["examples"] and not preview["stale"]
    assert [g["char"] for g in preview["glyphs"]] == ["正", "果", "结"]
    assert {r["char"]: r["status"] for r in preview["not_generated"]} == {"龘": "no_template", "，": "not_hanzi"}

    added = _wait(client, _commit(client, preview, excluded="结"))
    assert added["added"] == ["正", "果"] and added["writer_id"] == "w1" and not added["created_writer"]
    for table, old in rows.items():
        assert [r for r in dump(font)[table] if r in old] == old
    shown = client.get(f"{API}/writers/w1/glyphs/正").json()
    assert shown["auto_generated"] and [[s for s in v["strokes"]] for v in shown["variants"]] == preview["glyphs"][0]["variants"]
    assert not client.get(f"{API}/writers/w1/glyphs/永").json()["auto_generated"]
    assert client.get(f"{API}/writers/w1/glyphs/结").json()["variants"] == []

    # The layout cache notices, and the list can be narrowed to the generated characters
    second = _layout(client, doc["doc_id"])
    assert second["layout_id"] != first["layout_id"]
    assert not any(p["missing_glyphs"] for p in second["pages"])
    auto = _glyphs(client, show="auto")
    assert {g["char"] for g in auto["glyphs"]} == {"正", "果"} and auto["auto_generated_total"] == 2
    assert _glyphs(client)["total"] == len(KNOWN) + 2
    assert [g["auto_generated"] for g in _glyphs(client, search="永 结")["glyphs"]] == [False]
    assert len(_glyphs(client, offset=40, limit=5)["glyphs"]) == 2

    assert _error(_commit(client, preview)) == (404, "PREVIEW_NOT_FOUND")
    merge = client.get(f"{API}/font-supplements").json()["restorable"][0]
    assert merge["kind"] == "autofill" and merge["added"] == ["正", "果"]
    assert client.post(f"{API}/font-supplements/merges/{merge['merge_id']}/restore").status_code == 200
    assert font.read_bytes() == original


def test_marks_survive_restart_export_and_import(client: TestClient, tmp_path: Path) -> None:
    _wait(client, _commit(client, _preview(client, "正")))
    exported = (tmp_path / "fonts" / "mine.hwfont").read_bytes()
    with _app(tmp_path) as again:
        assert _glyphs(again, show="auto")["total"] == 1
    other = tmp_path / "other"
    (other / "fonts").mkdir(parents=True)
    with _app(other) as fresh:
        assert fresh.post(f"{API}/writers", files={"file": ("x.hwfont", exported)}).status_code == 200
        assert [g["char"] for g in _glyphs(fresh, show="auto")["glyphs"]] == ["正"]


def test_handwriting_takes_the_place_of_a_generated_character(client: TestClient, tmp_path: Path) -> None:
    _wait(client, _commit(client, _preview(client, "正果")))
    r = client.post(f"{API}/font-supplements/sheets", json={"writer_id": "w1", "chars": "正永", "repeats": 1})
    sheet = r.json()["sheet"]
    assert sheet["chars"] == sheet["remaining"] == ["正"] and r.json()["skipped"] == ["永"]
    folder = tmp_path / "data" / "font_builder" / "sheets" / sheet["sheet_id"]
    manifest = SheetManifest.load(folder / "manifest.json")
    paths = scan(manifest, folder / manifest.pdf_path, tmp_path / "scans")
    url = f"{API}/font-supplements/sheets/{sheet['sheet_id']}/scans"
    files = [("files", (p.name, p.read_bytes())) for p in paths]
    result = _wait(client, client.post(url, files=files, data={"ocr_check": "off"}))
    assert [(c["char"], c["status"], c["replaced"]) for c in result["chars"]] == [("正", "added", True)]
    now = client.get(f"{API}/writers/w1/glyphs/正").json()
    assert not now["auto_generated"] and now["variants"][0]["source"] == "scan"
    assert [g["char"] for g in _glyphs(client, show="auto")["glyphs"]] == ["果"]
    # Handwritten now, so the same scan does not replace it again
    result = _wait(client, client.post(url, files=files, data={"ocr_check": "off"}))
    assert [c["status"] for c in result["chars"]] == ["exists"]


def test_a_failed_merge_leaves_the_font_alone(client: TestClient, tmp_path: Path, monkeypatch: Any) -> None:
    font = tmp_path / "fonts" / "mine.hwfont"
    before = font.read_bytes()
    preview = _preview(client, "正")
    monkeypatch.setattr("hwbuilder.supplement._changed_rows", lambda *_a: ["variants"])
    _wait(client, _commit(client, preview), state="failed")
    assert font.read_bytes() == before and _glyphs(client, show="auto")["total"] == 0
    monkeypatch.undo()
    _wait(client, _commit(client, preview))  # not stuck, and the preview is still there


def test_previews_of_a_changed_font_and_bad_requests(client: TestClient) -> None:
    def create(**body: Any) -> Any:
        return client.post(f"{API}/font-autofill/previews", json={"writer_id": "w1", "chars": "正", **body})

    assert _error(create(writer_id="none")) == (404, "WRITER_NOT_FOUND")
    assert _error(create(chars=" 永")) == (422, "NO_CHARS")
    assert _error(create(chars="".join(chr(0x4E00 + i) for i in range(4100)))) == (422, "TOO_MANY_CHARS")
    ctx = client.app.state.ctx  # type: ignore[attr-defined]
    with ctx.autofill.busy:
        assert _error(create()) == (409, "AUTOFILL_BUSY")

    old, new = _preview(client, "正果"), _preview(client, "结")
    assert _error(_commit(client, old, excluded="正果")) == (422, "NO_CHARS")
    with ctx.supplements.busy:
        assert _error(_commit(client, new)) == (409, "SUPPLEMENT_BUSY")
    _wait(client, _commit(client, new))
    assert client.get(f"{API}/font-autofill/previews/{old['preview_id']}").json()["stale"]
    assert _error(_commit(client, old)) == (409, "PREVIEW_STALE")
    assert _error(client.get(f"{API}/font-autofill/previews/none")) == (404, "PREVIEW_NOT_FOUND")
    assert _error(client.get(f"{API}/writers/none/glyphs")) == (404, "WRITER_NOT_FOUND")


def test_demo_font_is_copied_not_changed(client: TestClient, tmp_path: Path) -> None:
    demo = tmp_path / "fonts" / "lin_kaishu.hwfont"
    shutil.copy(ROOT / "fonts" / "lin_kaishu.hwfont", demo)
    client.app.state.ctx.writers.rescan()  # type: ignore[attr-defined]
    before = demo.read_bytes()
    client.post(f"{API}/writers/active", json={"writer_id": DEMO})
    # The demo fonts hold every character that has built-in strokes, so give it one more template
    from hwbuilder import autofill

    templates = autofill.load_templates(None)
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(autofill, "load_templates", lambda _f: {**templates, "囧": templates["国" if "国" in templates else "果"]})
        preview = _preview(client, "囧", writer_id=DEMO)
    result = _wait(client, _commit(client, preview))
    assert result["created_writer"] and result["writer_id"] != DEMO and demo.read_bytes() == before
    assert result["writer_name"] == "林清河（补写）"
    assert client.get(f"{API}/writers/active").json()["writer"]["writer_id"] == result["writer_id"]
    assert [g["char"] for g in _glyphs(client, result["writer_id"], show="auto")["glyphs"]] == ["囧"]
