"""Writing history and setting a past job up again (MockGrbl)."""

from __future__ import annotations

from pathlib import Path
import shutil
import sqlite3
import time
from typing import Any, Iterator

from fastapi.testclient import TestClient
import pytest

from inkcraft.api.app import create_app
from inkcraft.config import Settings

ROOT = Path(__file__).resolve().parents[2]
API = "/api/v1"
LIN = "11111111-1111-4111-8111-111111111101"
CHEN = "22222222-2222-4222-8222-222222222202"
SU = "33333333-3333-4333-8333-333333333303"


def _settings(tmp_path: Path) -> Settings:
    fonts = tmp_path / "fonts"
    if not fonts.exists():
        fonts.mkdir()
        for name in ("lin_kaishu", "chen_xingshu", "su_engineering"):
            shutil.copy(ROOT / "fonts" / f"{name}.hwfont", fonts)
    return Settings(
        root_dir=ROOT,
        fonts_dir=fonts,
        data_dir=tmp_path / "data",
        frontend_dist_dir=tmp_path / "no_dist",
        mock_speed_multiplier=500.0,
    )


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    with TestClient(create_app(_settings(tmp_path))) as c:
        yield c


def _wait(cond: Any, timeout_s: float = 30.0) -> Any:
    deadline = time.monotonic() + timeout_s
    while not (value := cond()):
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.01)
    return value


def _document(client: TestClient, title: str = "家书", text: str = "永和九年") -> str:
    return client.post(f"{API}/documents/text", json={"title": title, "text": text}).json()["doc_id"]


def _layout(client: TestClient, doc_id: str | None, **config: Any) -> str:
    """Two pages: a field region on page 2 makes the second one."""
    region = {
        "region_id": "sign", "role": "field", "text": "永", "page_scope": "2",
        "x_mm": 30, "y_mm": 30, "width_mm": 60, "height_mm": 20,
    }
    body = {"doc_id": doc_id, "writer_id": LIN, "config": {"regions": [region], **config}}
    r = client.post(f"{API}/layouts", json=body).json()
    _wait(lambda: client.get(f"{API}/tasks/{r['task_id']}").json()["state"] == "done")
    return r["layout_id"]


def _connect(client: TestClient) -> None:
    body = {"port": "MOCK", "profile_id": "corexy_servo_a4", "mock": True}
    assert client.post(f"{API}/machine/connect", json=body).status_code == 200


def _start(client: TestClient, layout_id: str, pages: list[int]) -> str:
    r = client.post(f"{API}/jobs", json={"layout_id": layout_id, "page_indices": pages, "start_page_index": pages[0]})
    assert r.status_code == 201, r.text
    return r.json()["job_id"]


def _await_state(client: TestClient, job_id: str, state: str) -> None:
    _wait(lambda: client.get(f"{API}/jobs/{job_id}").json()["job_state"] == state)


def _history(client: TestClient) -> list[dict[str, Any]]:
    return client.get(f"{API}/jobs").json()["jobs"]


def test_finished_job_is_listed_and_can_be_set_up_again(client: TestClient) -> None:
    assert client.get(f"{API}/jobs").json() == {"jobs": [], "total": 0}
    doc_id = _document(client)
    layout_id = _layout(client, doc_id)
    _connect(client)
    job_id = _start(client, layout_id, [1])
    _await_state(client, job_id, "COMPLETED")
    _wait(lambda: _history(client)[0]["status"] == "completed")

    [item] = _history(client)
    assert item["document_name"].startswith("家书") and item["writer_name"]
    assert (item["page_indices"], item["pages_done"], item["layout_page_count"]) == ([1], 1, 2)
    assert item["stopped_at"] is None and item["end_reason"] is None and item["rewrite_blocker"] is None
    assert item["ended_at"] >= item["started_at"] and item["duration_s"] >= 0

    machine = client.app.state.ctx.machine
    sent: list[str] = []
    machine.transport.send_line = lambda line: sent.append(line)
    again = client.get(f"{API}/jobs/{job_id}/rewrite").json()
    assert (again["layout_id"], again["doc_id"], again["page_indices"]) == (layout_id, doc_id, [1])
    assert again["source_changed"] is False
    # Setting up is reading only: nothing sent, no job created.
    assert sent == [] and machine.machine_state.value == "IDLE" and len(_history(client)) == 1

    client.put(f"{API}/documents/{doc_id}/markdown", json={"markdown": "天朗气清"})
    again = client.get(f"{API}/jobs/{job_id}/rewrite").json()
    assert (again["layout_id"], again["source_changed"]) == (layout_id, True)


def test_stopped_and_continued_jobs_point_at_each_other(client: TestClient) -> None:
    layout_id = _layout(client, _document(client))
    _connect(client)
    first = _start(client, layout_id, [0, 1])
    _await_state(client, first, "WAIT_PAPER")
    assert (_history(client)[0]["status"], _history(client)[0]["ended_at"]) == ("active", None)

    # Looking a waiting job up for rewriting must leave it exactly as it is.
    before = client.get(f"{API}/jobs/current").json()
    assert client.get(f"{API}/jobs/{first}/rewrite").status_code == 200
    assert client.get(f"{API}/jobs/current").json() == before

    client.post(f"{API}/machine/estop")
    [item] = _history(client)
    assert (item["status"], item["end_reason"], item["pages_done"]) == ("aborted", "急停", 1)
    point = client.get(f"{API}/jobs/current").json()["recoverable"]
    assert client.get(f"{API}/jobs/{first}/rewrite").status_code == 200
    assert client.get(f"{API}/jobs/current").json()["recoverable"] == point

    client.post(f"{API}/machine/unlock")
    second = client.post(f"{API}/jobs/{first}/recover", json={}).json()["job_id"]
    _await_state(client, second, "COMPLETED")
    newer, older = _history(client)
    assert (newer["recovered_from"], older["continued_by"]) == (first, second)
    # The continuation wrote page 2 only; writing it again means both pages.
    assert newer["page_indices"] == [1]
    assert client.get(f"{API}/jobs/{second}/rewrite").json()["page_indices"] == [0, 1]


def test_missing_sources_are_named_instead_of_replaced(client: TestClient) -> None:
    doc_id = _document(client)
    mixed = _layout(
        client, doc_id, writer_mix=[{"writer_id": LIN}, {"writer_id": CHEN}]
    )
    plain = _layout(client, doc_id)
    _connect(client)
    jobs = {}
    for name, layout_id in (("mixed", mixed), ("plain", plain)):
        jobs[name] = _start(client, layout_id, [1])
        _await_state(client, jobs[name], "COMPLETED")
        _wait(lambda: client.app.state.ctx.machine.machine_state.value == "IDLE")

    def refusal(name: str) -> str | None:
        r = client.get(f"{API}/jobs/{jobs[name]}/rewrite")
        listed = next(i for i in _history(client) if i["job_id"] == jobs[name])["rewrite_blocker"]
        if r.status_code == 200:
            assert listed is None
            return None
        assert (r.status_code, r.json()["error"]["code"]) == (409, "REWRITE_UNAVAILABLE")
        assert r.json()["error"]["message"] == listed
        return listed

    client.post(f"{API}/writers/active", json={"writer_id": SU})  # The active writer cannot be deleted.
    assert client.delete(f"{API}/writers/{CHEN}").status_code == 200
    assert "1 套" in (refusal("mixed") or "") and refusal("plain") is None

    # The page's main writer is named even though it is gone.
    assert client.delete(f"{API}/writers/{LIN}").status_code == 200
    assert "「林清河」" in (refusal("plain") or "")

    assert client.delete(f"{API}/documents/{doc_id}").status_code == 200
    assert "「家书" in (refusal("plain") or "")
    assert all(item["document_name"].startswith("家书") for item in _history(client))
    assert client.get(f"{API}/jobs/none/rewrite").status_code == 404


def test_regions_without_a_document(client: TestClient) -> None:
    layout_id = _layout(client, None)
    _connect(client)
    job_id = _start(client, layout_id, [1])
    _await_state(client, job_id, "COMPLETED")
    again = client.get(f"{API}/jobs/{job_id}/rewrite").json()
    assert again["doc_id"] is None and again["document_name"]


def test_database_of_an_older_version_is_upgraded_in_place(tmp_path: Path) -> None:
    """2.1.0 had no names, no link between continued jobs, and left crashed jobs as STREAMING."""
    settings = _settings(tmp_path)
    settings.ensure_dirs()
    with sqlite3.connect(settings.DB_PATH) as old:
        old.executescript(
            """
            CREATE TABLE jobs (
                job_id TEXT PRIMARY KEY, layout_id TEXT NOT NULL, profile_id TEXT NOT NULL,
                state TEXT NOT NULL, page_indices_json TEXT NOT NULL,
                current_page_index INTEGER NOT NULL DEFAULT 0,
                last_stroke_index INTEGER NOT NULL DEFAULT 0,
                last_line_acked INTEGER NOT NULL DEFAULT 0,
                saved_wpos_json TEXT, progress_json TEXT, error_message TEXT,
                created_at TEXT NOT NULL, updated_at TEXT NOT NULL
            );
            INSERT INTO jobs (job_id, layout_id, profile_id, state, page_indices_json, created_at, updated_at)
            VALUES
                ('job_done', 'ly_gone', 'p', 'COMPLETED', '[0]', '2026-11-01T08:00:00Z', '2026-11-01T08:10:05Z'),
                ('job_lost', 'ly_gone', 'p', 'STREAMING', '[0, 1]', '2026-11-02T08:00:00Z', '2026-11-02T08:03:00Z');
            """
        )
    for _ in range(2):  # Opening an upgraded database again changes nothing.
        with TestClient(create_app(settings)) as client:
            lost, done = _history(client)
            assert (done["status"], done["duration_s"], done["pages_done"]) == ("completed", 605, 1)
            assert (lost["status"], lost["end_reason"], lost["pages_done"]) == ("interrupted", "程序退出或断电", 0)
            for item in (lost, done):
                assert item["document_name"] is None and item["writer_name"] is None
                assert item["layout_page_count"] is None and item["rewrite_blocker"]
            assert client.get(f"{API}/jobs/job_done/rewrite").status_code == 409
            page = client.get(f"{API}/jobs?limit=1&offset=1").json()
            assert (page["total"], [j["job_id"] for j in page["jobs"]]) == (2, ["job_done"])
