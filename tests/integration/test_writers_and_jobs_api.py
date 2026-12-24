"""REST flows for writer management, layout presets, and a multi-page writing job (MockGrbl)."""

from __future__ import annotations

from pathlib import Path
import shutil
import threading
import time
from typing import Any, Iterator

from fastapi.testclient import TestClient
import numpy as np
import pytest

from hwfont_sdk import HwFontMeta, HwFontWriter
from inkcraft.api.app import create_app
from inkcraft.config import Settings

ROOT = Path(__file__).resolve().parents[2]
API = "/api/v1"


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    fonts = tmp_path / "fonts"
    shutil.copytree(ROOT / "fonts", fonts, ignore=lambda _d, names: [n for n in names if n != "lin_kaishu.hwfont"])
    settings = Settings(
        root_dir=ROOT,
        fonts_dir=fonts,
        data_dir=tmp_path / "data",
        frontend_dist_dir=tmp_path / "no_dist",
        mock_speed_multiplier=200.0,
    )
    with TestClient(create_app(settings)) as c:
        yield c


def _error(resp: Any) -> tuple[int, str]:
    return resp.status_code, resp.json()["error"]["code"]


def _poll(client: TestClient, url: str, key: str, wanted: set[str], timeout_s: float = 20.0) -> dict:
    deadline = time.monotonic() + timeout_s
    while True:
        body = client.get(url).json()
        if body[key] in wanted:
            return body
        assert time.monotonic() < deadline, f"{url} stuck at {body}"
        time.sleep(0.03)


def test_writer_upload_coverage_and_delete(client: TestClient, tmp_path: Path) -> None:
    builtin = client.get(f"{API}/writers").json()["active_writer_id"]
    path = tmp_path / "mine.hwfont"
    font = HwFontWriter(path, HwFontMeta(writer_name="张三", writer_id="w_mine", preview_text="永和 永"))
    font.add_variant("永", [np.array([[100, 100], [900, 900]])])
    font.finalize()

    up = client.post(f"{API}/writers", files={"file": ("mine.hwfont", path.read_bytes())})
    assert up.status_code == 200 and up.json()["writer"]["writer_id"] == "w_mine"
    assert client.get(f"{API}/writers/active").json()["writer"]["writer_id"] == builtin

    cov = client.get(f"{API}/writers/w_mine/coverage").json()
    assert (cov["total_chars"], cov["unique_chars"], cov["covered"]) == (3, 2, 1)
    assert [m["char"] for m in cov["missing"]] == ["和"]
    doc = client.post(f"{API}/documents/text", json={"title": "t", "text": "永永缺"}).json()
    cov = client.get(f"{API}/writers/w_mine/coverage", params={"doc_id": doc["doc_id"]}).json()
    assert "缺" in {m["char"] for m in cov["missing"]} and "永" not in {m["char"] for m in cov["missing"]}

    glyph = client.get(f"{API}/writers/w_mine/glyphs/永").json()
    assert glyph["variants"][0]["strokes"] == [[100, 100, 900, 900]]
    assert client.get(f"{API}/writers/w_mine/glyphs/缺").json()["variants"] == []

    assert _error(client.delete(f"{API}/writers/{builtin}")) == (409, "WRITER_IN_USE")
    assert client.delete(f"{API}/writers/w_mine").json() == {"deleted": True}
    assert _error(client.delete(f"{API}/writers/w_mine")) == (404, "WRITER_NOT_FOUND")


def test_coverage_counts_what_a_formula_writes_and_not_its_source(client: TestClient, tmp_path: Path) -> None:
    path = tmp_path / "few.hwfont"
    font = HwFontWriter(path, HwFontMeta(writer_name="李四", writer_id="w_few"))
    for ch in "解x":
        font.add_variant(ch, [np.array([[100, 100], [900, 900]])])
    font.finalize()
    client.post(f"{API}/writers", files={"file": ("few.hwfont", path.read_bytes())})

    text = "解 $\\frac{x}{\\theta}$\n\n$$\\sqrt{x}+x$$"
    doc = client.post(f"{API}/documents/text", json={"title": "解", "text": text}).json()
    cov = client.get(f"{API}/writers/w_few/coverage", params={"doc_id": doc["doc_id"]}).json()
    created = client.post(f"{API}/layouts", json={"doc_id": doc["doc_id"], "writer_id": "w_few"}).json()
    assert _poll(client, f"{API}/tasks/{created['task_id']}", "state", {"done", "failed"})["state"] == "done"
    layout = client.get(f"{API}/layouts/{created['layout_id']}").json()
    lacking = {m["char"] for page in layout["pages"] for m in page["missing_glyphs"]}

    assert lacking == {"θ", "+"}
    assert {m["char"] for m in cov["missing"]} == lacking
    assert (cov["unique_chars"], cov["covered"]) == (4, 2)


def test_writer_upload_rejections(client: TestClient) -> None:
    def post(name: str, data: bytes) -> tuple[int, str]:
        return _error(client.post(f"{API}/writers", files={"file": (name, data)}))

    assert post("a.ttf", b"x") == (400, "INVALID_FILE_TYPE")
    assert post("a.hwfont", b"") == (400, "EMPTY_FILE")
    assert post("a.hwfont", b"not a font") == (422, "INVALID_HWFONT")
    assert _error(client.post(f"{API}/writers/active", json={"writer_id": "none"})) == (404, "WRITER_NOT_FOUND")
    assert _error(client.get(f"{API}/writers/none/coverage")) == (404, "WRITER_NOT_FOUND")


def test_user_layout_preset_crud(client: TestClient) -> None:
    preset = {"preset_id": "ignored", "name": "我的", "description": "", "config": {}}
    saved = client.put(f"{API}/layout/presets/my_preset", json=preset)
    assert saved.status_code == 200 and saved.json()["preset"]["preset_id"] == "my_preset"
    listed = client.get(f"{API}/layout/presets", params={"include_builtin": False}).json()["presets"]
    assert [p["preset_id"] for p in listed] == ["my_preset"]
    assert _error(client.put(f"{API}/layout/presets/bad.id", json=preset)) == (422, "INVALID_PRESET")
    assert client.delete(f"{API}/layout/presets/my_preset").json() == {"deleted": True}
    assert client.delete(f"{API}/layout/presets/my_preset").json() == {"deleted": False}


def _two_page_layout(client: TestClient) -> str:
    """Two short A4 pages: page 2 only exists because a field region targets it."""
    doc = client.post(f"{API}/documents/text", json={"title": "t", "text": "永和九年"}).json()
    region = {
        "region_id": "sign",
        "role": "field",
        "text": "永",
        "page_scope": "2",
        "x_mm": 30,
        "y_mm": 30,
        "width_mm": 60,
        "height_mm": 20,
    }
    r = client.post(f"{API}/layouts", json={"doc_id": doc["doc_id"], "config": {"regions": [region]}})
    assert r.status_code == 202, r.text
    task = _poll(client, f"{API}/tasks/{r.json()['task_id']}", "state", {"done", "failed"})
    assert task["state"] == "done", task
    layout_id = r.json()["layout_id"]
    assert client.get(f"{API}/layouts/{layout_id}").json()["page_count"] == 2
    return layout_id


def test_two_page_job_waits_for_paper_then_completes(client: TestClient) -> None:
    layout_id = _two_page_layout(client)
    assert _error(client.post(f"{API}/jobs", json={"layout_id": "none"})) == (404, "LAYOUT_NOT_FOUND")
    bad_page = {"layout_id": layout_id, "page_indices": [2]}
    assert _error(client.post(f"{API}/jobs", json=bad_page)) == (422, "INVALID_PAGE_INDEX")
    # Not connected yet.
    assert client.post(f"{API}/jobs", json={"layout_id": layout_id}).status_code == 409

    conn = {"port": "MOCK", "profile_id": "corexy_servo_a4", "mock": True}
    assert client.post(f"{API}/machine/connect", json=conn).status_code == 200
    job = client.post(f"{API}/jobs", json={"layout_id": layout_id})
    assert job.status_code == 201, job.text
    url = f"{API}/jobs/{job.json()['job_id']}"

    waiting = _poll(client, url, "job_state", {"WAIT_PAPER", "FAILED"})
    assert waiting["job_state"] == "WAIT_PAPER"
    assert client.post(f"{url}/paper-ready", json={"page_index": 1}).status_code == 200
    assert _poll(client, url, "job_state", {"COMPLETED", "FAILED"})["job_state"] == "COMPLETED"

    assert _error(client.get(f"{API}/jobs/none")) == (404, "JOB_NOT_FOUND")


def test_job_can_be_aborted_while_waiting_for_paper(client: TestClient) -> None:
    layout_id = _two_page_layout(client)
    conn = {"port": "MOCK", "profile_id": "corexy_servo_a4", "mock": True}
    assert client.post(f"{API}/machine/connect", json=conn).status_code == 200
    job_id = client.post(f"{API}/jobs", json={"layout_id": layout_id}).json()["job_id"]
    url = f"{API}/jobs/{job_id}"
    _poll(client, url, "job_state", {"WAIT_PAPER"})
    assert client.post(f"{url}/abort").json()["job_state"] == "ABORTED"
    assert _poll(client, url, "job_state", {"ABORTED"})["job_state"] == "ABORTED"
    # Without a built frontend the API still answers, and "/" is simply absent.
    assert client.get("/").status_code == 404


def test_a_layout_nobody_waits_for_is_given_up(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    ctx = client.app.state.ctx
    export, reached = ctx.page_exporter.export, threading.Event()

    def slow_export(*args, on_page, **kwargs):
        def held(done: int, total: int) -> None:
            reached.set()
            time.sleep(0.3)
            on_page(done, total)

        return export(*args, on_page=held, **kwargs)

    monkeypatch.setattr(ctx.page_exporter, "export", slow_export)
    doc = client.post(f"{API}/documents/text", json={"title": "长", "text": "永和九年"}).json()["doc_id"]
    created = client.post(f"{API}/layouts", json={"doc_id": doc, "config": {}}).json()
    assert reached.wait(10)
    assert client.delete(f"{API}/tasks/{created['task_id']}").status_code == 200
    task = _poll(client, f"{API}/tasks/{created['task_id']}", "state", {"done", "failed"})
    assert task["stage"] == "cancelled"
    assert client.get(f"{API}/layouts/{created['layout_id']}").status_code == 404
    assert not (ctx.settings.layouts_dir / created["layout_id"]).exists()

    monkeypatch.setattr(ctx.page_exporter, "export", export)
    again = client.post(f"{API}/layouts", json={"doc_id": doc, "config": {}}).json()
    assert _poll(client, f"{API}/tasks/{again['task_id']}", "state", {"done", "failed"})["state"] == "done"
    assert client.delete(f"{API}/tasks/tsk_none").status_code == 404
