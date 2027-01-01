"""Breakpoint recovery after E-Stop, alarm, abort, or a crashed process (MockGrbl)."""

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


def _settings(tmp_path: Path, data: str = "data", speed: float = 20.0) -> Settings:
    return Settings(
        root_dir=ROOT,
        fonts_dir=ROOT / "fonts",
        data_dir=tmp_path / data,
        frontend_dist_dir=tmp_path / "no_dist",
        mock_speed_multiplier=speed,
    )


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    with TestClient(create_app(_settings(tmp_path))) as c:
        yield c


def _wait(cond: Any, timeout_s: float = 30.0) -> Any:
    deadline = time.monotonic() + timeout_s
    while True:
        value = cond()
        if value:
            return value
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.01)


def _layout(client: TestClient, text: str = "永和九年岁在癸丑暮春之初" * 4) -> str:
    """Page 1 holds ``text``; page 2 exists because a field region targets it."""
    doc = client.post(f"{API}/documents/text", json={"title": "兰亭", "text": text}).json()
    region = {
        "region_id": "sign", "role": "field", "text": "永", "page_scope": "2",
        "x_mm": 30, "y_mm": 30, "width_mm": 60, "height_mm": 20,
    }
    r = client.post(f"{API}/layouts", json={"doc_id": doc["doc_id"], "config": {"regions": [region]}}).json()
    _wait(lambda: client.get(f"{API}/tasks/{r['task_id']}").json()["state"] == "done")
    return r["layout_id"]


def _connect(client: TestClient, profile: str = "corexy_servo_a4") -> None:
    body = {"port": "MOCK", "profile_id": profile, "mock": True}
    assert client.post(f"{API}/machine/connect", json=body).status_code == 200


def _current(client: TestClient) -> dict[str, Any]:
    return client.get(f"{API}/jobs/current").json()


def _strokes_reached(client: TestClient) -> int:
    """Strokes the simulated pen has really started (not merely acknowledged)."""
    m = client.app.state.ctx.machine
    snap = m._snapshot_breakpoint()
    if snap is None:
        return 0
    from inkcraft.grbl.resume import locate_resume_point

    return locate_resume_point(
        snap.compiled, snap.acked_line, (snap.wpos["x"], snap.wpos["y"]),
        start_line=snap.start_line, planner_blocks=snap.planner_blocks,
    )[0]


def _start_and_reach(client: TestClient, layout_id: str, strokes: int) -> str:
    job_id = client.post(f"{API}/jobs", json={"layout_id": layout_id}).json()["job_id"]
    _wait(lambda: _strokes_reached(client) >= strokes)
    return job_id


def _finish(client: TestClient, job_id: str) -> None:
    client.app.state.ctx.machine.transport.speed_multiplier = 500.0
    url = f"{API}/jobs/{job_id}"

    def step() -> bool:
        state = client.get(url).json()["job_state"]
        assert state in ("STREAMING", "WAIT_PAPER", "COMPLETED"), state
        if state == "WAIT_PAPER":
            client.post(f"{url}/paper-ready", json={"page_index": 1})
        return state == "COMPLETED"

    _wait(step)


def test_estop_unlock_zero_then_recover_finishes_both_pages(client: TestClient) -> None:
    layout_id = _layout(client)
    assert _current(client) == {"active": None, "recoverable": None}
    _connect(client)
    job_id = _start_and_reach(client, layout_id, 25)
    assert _current(client)["active"]["job_id"] == job_id

    before = _strokes_reached(client)
    client.post(f"{API}/machine/estop")
    point = _current(client)["recoverable"]
    assert point["job_id"] == job_id and point["document_name"].startswith("兰亭")
    assert (point["page_index"], point["remaining_pages"]) == (0, [0, 1])
    # Kept moving for a moment after `before` was sampled, but never by more than a planner.
    assert before <= point["stroke_index"] <= before + 6

    # Still locked: no motion of any kind.
    assert client.post(f"{API}/jobs/{job_id}/recover", json={}).status_code == 409
    client.post(f"{API}/machine/unlock")
    client.post(f"{API}/machine/zero", json={"axes": ["X", "Y"]})

    target = {"layout_id": layout_id, "page_index": 0, "stroke_index": point["stroke_index"]}
    moved = client.post(f"{API}/machine/move-to-start", json=target).json()
    assert (moved["source"], moved["stroke_index"]) == ("resume_breakpoint", point["stroke_index"])

    sent: list[str] = []
    transport = client.app.state.ctx.machine.transport
    original = transport.send_line
    transport.send_line = lambda line: (sent.append(line), original(line))[1]
    r = client.post(f"{API}/jobs/{job_id}/recover", json={})
    assert r.status_code == 201, r.text
    _wait(lambda: any(line.startswith("G1 X") for line in sent))
    # Units and pen-up come first, and the first inked move starts at the breakpoint.
    assert sent.index("G21") < sent.index("M5") < next(i for i, s in enumerate(sent) if s.startswith("M3"))
    first_travel = next(line for line in sent if line.startswith("G0 X"))
    assert first_travel.startswith(f"G0 X{moved['target']['x']:.3f} Y{moved['target']['y']:.3f}")

    _finish(client, r.json()["job_id"])
    assert _current(client) == {"active": None, "recoverable": None}


def test_recover_can_rewind_but_rejects_strokes_and_pages_outside_the_job(client: TestClient) -> None:
    layout_id = _layout(client)
    _connect(client)
    job_id = _start_and_reach(client, layout_id, 10)
    client.post(f"{API}/jobs/{job_id}/abort")
    url = f"{API}/jobs/{job_id}/recover"

    def code(body: dict[str, Any]) -> tuple[int, str]:
        r = client.post(url, json=body)
        return r.status_code, r.json()["error"]["code"]

    assert code({"stroke_index": 10**6}) == (422, "INVALID_STROKE_INDEX")
    assert code({"page_index": 5}) == (422, "INVALID_PAGE_INDEX")
    assert client.post(f"{API}/jobs/none/recover", json={}).status_code == 404

    r = client.post(url, json={"stroke_index": 3})
    assert r.status_code == 201, r.text
    assert code({}) == (409, "JOB_ACTIVE")
    client.post(f"{API}/machine/estop")
    # Interrupted again: the breakpoint now belongs to the newer job and never precedes its start.
    point = _current(client)["recoverable"]
    assert point["job_id"] == r.json()["job_id"] and point["stroke_index"] >= 3


def test_recovery_never_auto_zeroes_at_the_breakpoint(client: TestClient) -> None:
    """The Kuixiang profile zeroes on start; doing so over the breakpoint would shift the page."""
    layout_id = _layout(client)
    _connect(client, "kx_grbl_stepper_z")
    job_id = _start_and_reach(client, layout_id, 10)
    client.post(f"{API}/machine/estop")
    client.post(f"{API}/machine/unlock")
    client.post(f"{API}/machine/zero", json={"axes": ["X", "Y"]})

    sent: list[str] = []
    transport = client.app.state.ctx.machine.transport
    original = transport.send_line
    transport.send_line = lambda line: (sent.append(line), original(line))[1]
    assert client.post(f"{API}/jobs/{job_id}/recover", json={}).status_code == 201
    _wait(lambda: any(line.startswith("G1 X") for line in sent))
    assert not [line for line in sent if line.startswith("G92")]


def test_interrupted_while_waiting_for_paper_offers_the_next_page(client: TestClient) -> None:
    layout_id = _layout(client, "永")
    _connect(client)
    job_id = client.post(f"{API}/jobs", json={"layout_id": layout_id}).json()["job_id"]
    _wait(lambda: client.get(f"{API}/jobs/{job_id}").json()["job_state"] == "WAIT_PAPER")
    active = _current(client)["active"]
    assert (active["job_state"], active["current_page_index"], active["next_page_index"]) == ("WAIT_PAPER", 0, 1)

    client.post(f"{API}/machine/estop")
    point = _current(client)["recoverable"]
    assert (point["page_index"], point["stroke_index"], point["remaining_pages"]) == (1, 0, [1])
    client.post(f"{API}/machine/unlock")
    r = client.post(f"{API}/jobs/{job_id}/recover", json={})
    assert r.status_code == 201, r.text
    _finish(client, r.json()["job_id"])


def test_grbl_alarm_ends_the_job_and_keeps_a_breakpoint(client: TestClient) -> None:
    layout_id = _layout(client)
    _connect(client)
    job_id = _start_and_reach(client, layout_id, 10)
    client.app.state.ctx.machine._handle_rx_line("ALARM:1")
    now = _current(client)
    assert now["active"] is None
    assert now["recoverable"]["job_state"] == "FAILED" and now["recoverable"]["stroke_index"] >= 9
    assert client.get(f"{API}/jobs/{job_id}").json()["job_state"] == "FAILED"


def test_power_loss_resumes_from_a_stroke_the_pen_had_reached(client: TestClient, tmp_path: Path) -> None:
    """Snapshot the data directory mid-job, as a killed process would leave it, and reopen it."""
    layout_id = _layout(client, "永和九年岁在癸丑暮春之初" * 12)
    _connect(client)
    job_id = _start_and_reach(client, layout_id, 25)
    ctx = client.app.state.ctx
    # Breakpoints are written about once a second, which is many strokes at simulation speed.
    _wait(lambda: (ctx.db.get_latest_checkpoint(job_id) or {}).get("stroke_index", 0) > 0)
    src = tmp_path / "data"
    dst = tmp_path / "after_crash"
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns(f"{ctx.settings.DB_PATH.name}*"))
    with sqlite3.connect(ctx.settings.DB_PATH) as live, sqlite3.connect(dst / ctx.settings.DB_PATH.name) as copy:
        live.backup(copy)
    reached = _strokes_reached(client)

    with TestClient(create_app(_settings(tmp_path, "after_crash"))) as reopened:
        point = _current(reopened)["recoverable"]
        assert point["job_id"] == job_id and point["job_state"] == "STREAMING"
        # Strokes still queued in GRBL are lost with the power, so never resume past the pen.
        assert 0 < point["stroke_index"] <= reached
        _connect(reopened)
        r = reopened.post(f"{API}/jobs/{job_id}/recover", json={})
        assert r.status_code == 201, r.text
        _finish(reopened, r.json()["job_id"])


def test_interrupted_again_before_the_first_stroke_of_a_page(client: TestClient) -> None:
    layout_id = _layout(client)
    _connect(client)
    job_id = client.post(f"{API}/jobs", json={"layout_id": layout_id, "page_indices": [0, 1, 0]}).json()["job_id"]
    client.app.state.ctx.machine.transport.speed_multiplier = 500.0
    _wait(lambda: client.get(f"{API}/jobs/{job_id}").json()["job_state"] == "WAIT_PAPER")
    client.post(f"{API}/machine/estop")
    point = _current(client)["recoverable"]
    assert (point["page_index"], point["stroke_index"], point["remaining_pages"]) == (1, 0, [1])

    client.post(f"{API}/machine/unlock")
    client.post(f"{API}/machine/zero", json={"axes": ["X", "Y"]})
    client.app.state.ctx.machine.transport.speed_multiplier = 0.01
    again = client.post(f"{API}/jobs/{job_id}/recover", json={}).json()["job_id"]
    client.post(f"{API}/machine/estop")
    point = _current(client)["recoverable"]
    assert point is not None, "the page that was never written is still to be written"
    assert (point["job_id"], point["page_index"], point["stroke_index"]) == (again, 1, 0)
