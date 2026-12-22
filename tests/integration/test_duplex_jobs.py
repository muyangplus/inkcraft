"""Writing both sides through the API: order, prompts, interruption and recovery (MockGrbl)."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path
import time
from typing import Any

from fastapi.testclient import TestClient
import pytest

from inkcraft.api.app import create_app
from inkcraft.config import Settings

ROOT = Path(__file__).resolve().parents[2]
API = "/api/v1"


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    settings = Settings(
        root_dir=ROOT,
        fonts_dir=ROOT / "fonts",
        data_dir=tmp_path / "data",
        frontend_dist_dir=tmp_path / "no_dist",
        mock_speed_multiplier=200.0,
    )
    with TestClient(create_app(settings)) as c:
        c.post(f"{API}/machine/connect", json={"port": "MOCK", "profile_id": "corexy_servo_a4", "mock": True})
        yield c


@pytest.fixture
def events(client: TestClient) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    client.app.state.ctx.event_bus.add_sync_listener(
        lambda env: out.append(env["data"]) if env["type"] == "job.event" else None
    )
    return out


def _wait(cond: Callable[[], Any], timeout_s: float = 40.0) -> Any:
    deadline = time.monotonic() + timeout_s
    while not (value := cond()):
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.01)
    return value


def _layout(client: TestClient, pages: int, pens: dict[int, str] | None = None) -> str:
    """One short field region per page; ``pens`` maps page numbers to the pen of that region."""
    doc = client.post(f"{API}/documents/text", json={"title": "t", "text": "永"}).json()
    regions = [
        {
            "region_id": f"r{n}", "role": "field", "text": "永和九年", "page_scope": str(n),
            "x_mm": 30, "y_mm": 60, "width_mm": 80, "height_mm": 20,
            "pen_id": (pens or {}).get(n),
        }
        for n in range(1, pages + 1)
    ]
    config = {"regions": regions, "ink": {"enabled": pens is not None}}
    r = client.post(f"{API}/layouts", json={"doc_id": doc["doc_id"], "config": config}).json()
    _wait(lambda: client.get(f"{API}/tasks/{r['task_id']}").json()["state"] == "done")
    assert client.app.state.ctx.db.get_layout(r["layout_id"])["page_count"] == pages
    return r["layout_id"]


def _start(client: TestClient, layout_id: str, **body: Any) -> str:
    r = client.post(f"{API}/jobs", json={"layout_id": layout_id, **body})
    assert r.status_code == 201, r.text
    return r.json()["job_id"]


def _wait_paper(client: TestClient, job_id: str) -> dict[str, Any]:
    def waiting() -> dict[str, Any] | None:
        job = client.get(f"{API}/jobs/{job_id}").json()
        assert job["job_state"] in ("STREAMING", "WAIT_PAPER"), job["job_state"]
        return job if job["job_state"] == "WAIT_PAPER" else None

    return _wait(waiting)


def _run_to_end(client: TestClient, job_id: str, changes: int) -> list[tuple[int, bool]]:
    """Confirm every prompt; returns (page number asked for, whether the stack is turned)."""
    prompts = []
    for _ in range(changes):
        job = _wait_paper(client, job_id)
        prompts.append((job["next_page_index"] + 1, bool(job["next_sheet"] and job["next_sheet"]["flip"])))
        client.post(f"{API}/jobs/{job_id}/paper-ready", json={"page_index": job["next_page_index"]})
    _wait(lambda: client.get(f"{API}/jobs/{job_id}").json()["job_state"] == "COMPLETED")
    return prompts


def _written(events: list[dict[str, Any]]) -> list[int]:
    return [e["page_index"] + 1 for e in events if e["event"] == "page_done"]


def test_odd_page_count_writes_fronts_then_backs(client: TestClient, events: list[dict[str, Any]]) -> None:
    layout_id = _layout(client, 5)
    job_id = _start(client, layout_id, duplex=True)
    assert _run_to_end(client, job_id, 4) == [(3, False), (5, False), (2, True), (4, False)]
    assert _written(events) == [1, 3, 5, 2, 4]
    flip = next(e for e in events if e["event"] == "paper_change_required" and e["sheet"]["flip"])
    assert (flip["completed_page_index"], flip["page_index"]) == (4, 1)
    assert flip["sheet"]["on_top"] and flip["sheet"]["blank_backs"] == [4]
    assert "翻面" in flip["message"] and "第 2 页" in flip["message"]
    assert client.get(f"{API}/jobs/current").json() == {"active": None, "recoverable": None}


def test_without_the_option_nothing_changes(client: TestClient, events: list[dict[str, Any]]) -> None:
    job_id = _start(client, _layout(client, 3))
    job = _wait_paper(client, job_id)
    assert (job["duplex"], job["next_page_index"], job["next_sheet"]) == (False, 1, None)
    assert _run_to_end(client, job_id, 2) == [(2, False), (3, False)]
    assert _written(events) == [1, 2, 3]
    messages = [e["message"] for e in events if e["event"] == "paper_change_required"]
    assert messages[0] == "第 1 页已完成，请更换新纸后确认继续第 2 页"


def test_part_of_the_pages_starting_on_a_back(client: TestClient, events: list[dict[str, Any]]) -> None:
    layout_id = _layout(client, 4)
    # The start page must not be looked up in the reordered list, which would skip both fronts.
    job_id = _start(client, layout_id, page_indices=[1, 2, 3], start_page_index=1, duplex=True)
    assert _run_to_end(client, job_id, 2) == [(2, True), (4, False)]
    assert _written(events) == [3, 2, 4]


def test_a_single_page_ignores_the_option(client: TestClient) -> None:
    job_id = _start(client, _layout(client, 1), duplex=True)
    assert client.get(f"{API}/jobs/{job_id}").json()["duplex"] is False
    assert _run_to_end(client, job_id, 0) == []


def test_aborting_at_the_turn_recovers_with_the_turn(client: TestClient, events: list[dict[str, Any]]) -> None:
    job_id = _start(client, _layout(client, 3), duplex=True)
    _wait_paper(client, job_id)
    client.post(f"{API}/jobs/{job_id}/paper-ready", json={"page_index": 2})
    assert _wait_paper(client, job_id)["next_page_index"] == 1
    client.post(f"{API}/jobs/{job_id}/abort")
    point = client.get(f"{API}/jobs/current").json()["recoverable"]
    assert (point["page_index"], point["stroke_index"], point["remaining_pages"]) == (1, 0, [1])
    assert point["duplex"] and point["next_sheet"]["flip"]
    assert point["next_sheet"]["sheet_page_index"] == 0

    recovered = client.post(f"{API}/jobs/{job_id}/recover", json={}).json()["job_id"]
    assert _run_to_end(client, recovered, 0) == []
    assert _written(events) == [1, 3, 2]


def test_estop_on_a_front_recovers_the_rest_in_duplex_order(
    client: TestClient, events: list[dict[str, Any]]
) -> None:
    job_id = _start(client, _layout(client, 4), duplex=True)
    _wait_paper(client, job_id)
    machine = client.app.state.ctx.machine
    machine.transport.speed_multiplier = 5.0
    client.post(f"{API}/jobs/{job_id}/paper-ready", json={"page_index": 2})
    _wait(lambda: machine.streamer.last_acked_line > 30)
    client.post(f"{API}/machine/estop")
    # Waiting for the operator, not finished, and no motion until unlocked.
    assert client.get(f"{API}/jobs/{job_id}").json()["job_state"] == "ABORTED"
    assert client.post(f"{API}/jobs/{job_id}/recover", json={}).status_code == 409
    point = client.get(f"{API}/jobs/current").json()["recoverable"]
    assert (point["page_index"], point["remaining_pages"]) == (2, [2, 1, 3])
    assert (point["next_sheet"] is None) == (point["stroke_index"] > 0)

    client.post(f"{API}/machine/unlock")
    client.post(f"{API}/machine/zero", json={"axes": ["X", "Y"]})
    machine.transport.speed_multiplier = 200.0
    recovered = client.post(f"{API}/jobs/{job_id}/recover", json={}).json()["job_id"]
    job = _wait_paper(client, recovered)
    # Page 1 was finished by the interrupted job, so nobody claims to know where its sheet lies.
    assert job["duplex"] and job["next_sheet"]["flip"] and not job["next_sheet"]["on_top"]
    assert _run_to_end(client, recovered, 2) == [(2, True), (4, False)]
    assert _written(events) == [1, 3, 2, 4]


def test_recovery_at_the_turn_names_the_pen_of_the_back(client: TestClient, events: list[dict[str, Any]]) -> None:
    job_id = _start(client, _layout(client, 3, {2: "red"}), duplex=True)
    client.post(f"{API}/jobs/{job_id}/paper-ready", json={"page_index": _wait_paper(client, job_id)["next_page_index"]})
    waiting = _wait(lambda: (j := _wait_paper(client, job_id))["next_page_index"] == 1 and j)
    assert (waiting["pen"]["name"], waiting["pen_change"], waiting["next_sheet"]["flip"]) == ("红色", True, True)
    client.post(f"{API}/jobs/{job_id}/abort")
    point = client.get(f"{API}/jobs/current").json()["recoverable"]
    assert (point["page_index"], point["pen"]["name"], point["next_sheet"]["flip"]) == (1, "红色", True)
    recovered = client.post(f"{API}/jobs/{job_id}/recover", json={}).json()["job_id"]
    assert _run_to_end(client, recovered, 0) == []
    assert _written(events) == [1, 3, 2]


def test_history_remembers_duplex(client: TestClient) -> None:
    layout_id = _layout(client, 3)
    job_id = _start(client, layout_id, duplex=True)
    _run_to_end(client, job_id, 2)
    _wait(lambda: client.get(f"{API}/jobs").json()["jobs"][0]["status"] == "completed")
    [item] = client.get(f"{API}/jobs").json()["jobs"]
    assert (item["duplex"], item["page_indices"], item["pages_done"]) == (True, [0, 2, 1], 3)
    assert client.get(f"{API}/jobs/{job_id}/rewrite").json()["duplex"] is True


def test_an_alignment_of_the_fronts_is_not_used_for_the_backs(client: TestClient) -> None:
    layout_id = _layout(client, 2)
    machine = client.app.state.ctx.machine
    machine.zero()
    for index, point in enumerate([(20.0, 20.0), (150.0, 200.0)]):
        machine._send_sync_lines(["G0 X{:.3f} Y{:.3f}".format(*machine._page_to_machine(*point))], timeout=5.0)
        machine.record_alignment_mark(index, point, 210.0, 297.0)
    machine.confirm_alignment()
    refused = client.post(f"{API}/jobs", json={"layout_id": layout_id, "duplex": True})
    assert (refused.status_code, refused.json()["error"]["code"]) == (409, "DUPLEX_WITH_ALIGNMENT")
    assert machine.machine_state.value == "IDLE"
    machine.clear_alignment()
    _run_to_end(client, _start(client, layout_id, duplex=True), 1)


def test_the_zero_point_is_locked_at_the_turn_as_at_any_paper_change(client: TestClient) -> None:
    job_id = _start(client, _layout(client, 2), duplex=True)
    assert _wait_paper(client, job_id)["next_sheet"]["flip"]
    before = client.get(f"{API}/machine/status").json()["work_zero"]
    assert client.post(f"{API}/machine/zero", json={"axes": ["X", "Y"]}).status_code == 409
    assert client.get(f"{API}/machine/status").json()["work_zero"] == before
    _run_to_end(client, job_id, 1)
