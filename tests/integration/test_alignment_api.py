"""Two-mark alignment against MockGrbl: where the pen goes, and what ends an alignment."""

from __future__ import annotations

from collections.abc import Callable, Iterator
import math
from pathlib import Path
import re
import sqlite3
import time
from typing import Any

from fastapi.testclient import TestClient
import pytest

from inkcraft.api.app import create_app
from inkcraft.config import Settings
from inkcraft.core.db import Database

ROOT = Path(__file__).resolve().parents[2]
API = "/api/v1"
ALIGN = f"{API}/machine/alignment"
KX = "kx_grbl_stepper_z"  # auto_zero_on_start, page-down is machine -Y
SERVO = "corexy_servo_a4"
W, H = 210.0, 297.0
MARKS = ((40.0, 40.0), (170.0, 240.0))


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    settings = Settings(
        root_dir=ROOT, fonts_dir=ROOT / "fonts", data_dir=tmp_path / "data",
        frontend_dist_dir=tmp_path / "no_dist", mock_speed_multiplier=200.0,
    )
    with TestClient(create_app(settings)) as c:
        yield c


def _wait(cond: Any, timeout_s: float = 60.0) -> None:
    deadline = time.monotonic() + timeout_s
    while not cond():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.01)


def _machine(client: TestClient) -> Any:
    return client.app.state.ctx.machine  # type: ignore[attr-defined]


def _status(client: TestClient) -> dict[str, Any]:
    return client.get(f"{API}/machine/status").json()


def _connect(client: TestClient, profile: str = KX) -> None:
    body = {"port": "MOCK", "profile_id": profile, "mock": True}
    assert client.post(f"{API}/machine/connect", json=body).status_code == 200


def _zero(client: TestClient) -> None:
    assert client.post(f"{API}/machine/zero", json={"axes": ["X", "Y"]}).status_code == 200


def _on_sheet(client: TestClient, x: float, y: float, dx: float = 3.0, dy: float = 2.0, turn: float = 1.0) -> tuple[float, float]:
    """Work coordinates of a printed point on a sheet that was turned by hand and pushed aside."""
    a = math.radians(turn)
    bx, by = x * math.cos(a) - y * math.sin(a) + dx, x * math.sin(a) + y * math.cos(a) + dy
    return bx, -by if _machine(client).profile.y_axis == "up" else by


def _mark(client: TestClient, index: int, page: tuple[float, float], **sheet: float) -> Any:
    x, y = _on_sheet(client, *page, **sheet)
    r = client.post(f"{API}/machine/move-to", json={"x": x, "y": y})
    assert r.status_code == 200, r.text
    body = {"x_mm": page[0], "y_mm": page[1], "page_width_mm": W, "page_height_mm": H}
    return client.put(f"{ALIGN}/marks/{index}", json=body)


def _align(client: TestClient, **sheet: float) -> dict[str, Any]:
    _zero(client)
    for i, page in enumerate(MARKS):
        r = _mark(client, i, page, **sheet)
        assert r.status_code == 200, r.text
    r = client.post(f"{ALIGN}/confirm")
    assert r.status_code == 200, r.text
    assert _status(client)["aligned"] is True
    return r.json()


def _layout(client: TestClient, text: str = "永和九年岁在癸丑", *, second_page: bool = False) -> str:
    doc = client.post(f"{API}/documents/text", json={"title": "兰亭", "text": text}).json()
    regions = [
        {
            "region_id": "sign", "role": "field", "text": "永", "page_scope": "2",
            "x_mm": 30, "y_mm": 30, "width_mm": 60, "height_mm": 20,
        }
    ] if second_page else []
    r = client.post(f"{API}/layouts", json={"doc_id": doc["doc_id"], "config": {"regions": regions}}).json()
    _wait(lambda: client.get(f"{API}/tasks/{r['task_id']}").json()["state"] == "done")
    return r["layout_id"]


def _record(client: TestClient) -> list[str]:
    transport = _machine(client).transport
    sent: list[str] = []
    original = transport.send_line
    transport.send_line = lambda line: (sent.append(line), original(line))[1]
    return sent


def _events(client: TestClient) -> list[dict[str, Any]]:
    seen: list[dict[str, Any]] = []
    client.app.state.ctx.event_bus.add_sync_listener(  # type: ignore[attr-defined]
        lambda e: seen.append(e["data"]) if e["type"] == "alarm" else None
    )
    return seen


def _expected_starts(client: TestClient, layout_id: str, page: int = 0) -> list[tuple[float, float]]:
    composed = client.app.state.ctx.load_composed_page(layout_id, page)  # type: ignore[attr-defined]
    from inkcraft.gcode.compiler import _fuse_touching_strokes

    return [_on_sheet(client, pts[0], pts[1]) for _, pts in _fuse_touching_strokes(composed.strokes)]


def _pen_down_places(sent: list[str]) -> list[tuple[float, float]]:
    """Where the pen was lowered, following only what was really sent."""
    at, down = (0.0, 0.0), []
    for line in sent:
        words = dict((w[0], float(w[1:])) for w in re.findall(r"[XYZ][-\d.]+", line))
        at = (words.get("X", at[0]), words.get("Y", at[1]))
        if line.startswith("G1 Z"):
            down.append(at)
    return down


def test_pen_writes_on_the_sheet_and_auto_zero_is_skipped(client: TestClient) -> None:
    layout_id = _layout(client, second_page=True)
    _connect(client)
    assert _machine(client).profile.auto_zero_on_start
    stored = _machine(client).base_profile
    active = _align(client)["active"]
    assert active["rotation_deg"] == pytest.approx(1.0, abs=0.01) and active["residual_mm"] < 0.01
    # Neither the stored profile nor the one kept for saving is touched.
    assert _machine(client).base_profile == stored
    saved = client.get(f"{API}/machine/profiles").json()["profiles"]
    assert next(p for p in saved if p["profile_id"] == KX)["offset_mm"] == {"x": 0.0, "y": 0.0}

    # The canvas shows the pen where it stands on the sheet: still on the second mark.
    pos = _status(client)["page_pos"]
    assert (pos["x"], pos["y"]) == pytest.approx(MARKS[1], abs=0.02)
    transport = _machine(client).transport
    zero = list(transport._wco)
    starts = _expected_starts(client, layout_id)
    r = client.post(f"{API}/machine/move-to-start", json={"layout_id": layout_id, "page_index": 0})
    assert r.status_code == 200, r.text
    assert [m - z for m, z in zip(transport._mpos, zero)][:2] == pytest.approx(starts[0], abs=0.01)
    client.post(f"{API}/machine/move-to", json={"x": 60, "y": 80, "space": "page"})
    assert transport._mpos[:2] == pytest.approx(_on_sheet(client, 60, 80), abs=0.01)

    sent = _record(client)
    assert client.post(f"{API}/machine/frame", json={"layout_id": layout_id, "page_index": 0}).status_code == 200
    _wait(lambda: _status(client)["machine_state"] == "IDLE")
    box = client.app.state.ctx.load_composed_page(layout_id, 0).bbox  # type: ignore[attr-defined]
    corner = next(line for line in sent if line.startswith("G0 X"))
    x, y = (float(w[1:]) for w in corner.split()[1:3])
    assert (x, y) == pytest.approx(_on_sheet(client, box[0], box[1]), abs=0.01)

    del sent[:]
    job_id = client.post(f"{API}/jobs", json={"layout_id": layout_id}).json()["job_id"]
    _wait(lambda: client.get(f"{API}/jobs/{job_id}").json()["job_state"] == "WAIT_PAPER")
    down = _pen_down_places(sent)
    assert len(down) == len(starts) and all(d == pytest.approx(s, abs=0.002) for d, s in zip(down, starts))
    # Every sheet goes in the same place, so the next page needs nothing new.
    del sent[:]
    client.post(f"{API}/jobs/{job_id}/paper-ready", json={"page_index": 1})
    _wait(lambda: client.get(f"{API}/jobs/{job_id}").json()["job_state"] == "COMPLETED")
    second = _expected_starts(client, layout_id, 1)
    assert _pen_down_places(sent)[0] == pytest.approx(second[0], abs=0.002)
    assert not [line for line in sent if line.startswith("G92")] and transport._wco == zero
    assert _status(client)["aligned"] is True

    assert client.delete(ALIGN).json()["active"] is None
    assert _machine(client).profile == stored and _status(client)["aligned"] is False


def test_marks_are_checked_when_recorded(client: TestClient) -> None:
    _connect(client)
    body = {"x_mm": 40, "y_mm": 40, "page_width_mm": W, "page_height_mm": H}
    r = client.put(f"{ALIGN}/marks/0", json=body)
    assert r.status_code == 409 and "0 点" in r.json()["error"]["message"]
    _zero(client)
    assert client.post(f"{ALIGN}/confirm").status_code == 409
    client.post(f"{API}/machine/pen", json={"state": "down"})
    r = client.put(f"{ALIGN}/marks/0", json=body)
    assert r.json()["result"] is None and [m["index"] for m in r.json()["marks"]] == [0]
    assert _status(client)["pen"] == "up", "the next jog must not draw across the form"
    r = client.put(f"{ALIGN}/marks/1", json={**body, "x_mm": 60})
    assert r.status_code == 422 and "40 mm" in r.json()["error"]["message"]
    assert _status(client)["alignment_marks"] == 1
    # The same place for two far marks: solved, refused, and not confirmable.
    r = client.put(f"{ALIGN}/marks/1", json={**body, "x_mm": 160})
    assert r.json()["result"] is None and "相差" in r.json()["error"]
    r = client.post(f"{ALIGN}/confirm")
    assert (r.status_code, r.json()["error"]["code"]) == (422, "ALIGNMENT_UNUSABLE")
    # Marks on another sheet size start over.
    r = client.put(f"{ALIGN}/marks/1", json={**body, "page_width_mm": 182, "page_height_mm": 257})
    assert [m["index"] for m in r.json()["marks"]] == [1]


def _put_profile(client: TestClient, change: dict[str, Any], profile_id: str = KX) -> None:
    profiles = client.get(f"{API}/machine/profiles").json()["profiles"]
    prof = next(p for p in profiles if p["profile_id"] == profile_id)
    r = client.put(f"{API}/machine/profiles/{profile_id}", json={**prof, **change})
    assert r.status_code == 200, r.text


def _raw(command: str) -> Callable[[TestClient], Any]:
    return lambda c: c.post(f"{API}/machine/raw", json={"command": command})


def _macro(client: TestClient) -> None:
    _put_profile(client, {"macros": [{"name": "归零", "gcode": "G92 X0 Y0"}]})
    assert _status(client)["aligned"] is True
    assert client.post(f"{API}/machine/macros/0/run").status_code == 200


ENDS: dict[str, Callable[[TestClient], Any]] = {
    "zero": _zero,
    "zero one axis": lambda c: c.post(f"{API}/machine/zero", json={"axes": ["X"]}),
    "console G92": _raw("G92 X0 Y0"),
    "console G54": _raw("G55"),
    "console steps": _raw("$100=251"),
    "macro": _macro,
    "estop": lambda c: c.post(f"{API}/machine/estop"),
    "alarm": lambda c: _machine(c).transport.inject_alarm(1),
    "board reset": lambda c: _machine(c)._handle_rx_line("Grbl 1.1h ['$' for help]"),
    "unplugged": lambda c: _machine(c).transport.inject_disconnect(),
    "disconnect": lambda c: c.post(f"{API}/machine/disconnect"),
    "home": lambda c: c.post(f"{API}/machine/home"),
    "firmware panel": lambda c: c.put(f"{API}/machine/grbl-settings", json={"settings": {"$101": 251}}),
    "other profile": lambda c: _connect(c, SERVO),
    "profile geometry": lambda c: _put_profile(c, {"offset_mm": {"x": 1, "y": 0}}),
}


@pytest.mark.parametrize("cause", list(ENDS))
def test_whatever_moves_the_zero_ends_the_alignment(client: TestClient, cause: str) -> None:
    _connect(client)
    _align(client)
    assert _mark(client, 0, MARKS[0]).status_code == 200  # A second alignment is half measured.
    events = _events(client)
    ENDS[cause](client)
    _wait(lambda: not _status(client)["aligned"], 10.0)
    now = client.get(ALIGN).json()
    assert now["active"] is None and now["marks"] == [] and _status(client)["alignment_marks"] == 0
    told = [e for e in events if e["code"] == "ALIGNMENT_CLEARED"]
    assert len(told) == 1 and "纸张对位已失效" in told[0]["message"]
    machine = _machine(client)
    assert machine.profile == machine.base_profile


def test_what_leaves_the_zero_alone_keeps_the_alignment(client: TestClient) -> None:
    _connect(client)
    _align(client)
    events = _events(client)
    client.post(f"{API}/machine/zero", json={"axes": ["Z"]})
    client.post(f"{API}/machine/jog", json={"dx": -5, "dy": -5})
    _wait(lambda: _status(client)["machine_state"] == "IDLE")
    _raw("$$")(client)
    _raw("G0 X10 Y-10")(client)
    _put_profile(client, {"feed_draw": 1234.0})
    assert _status(client)["aligned"] is True and _machine(client).profile.feed_draw == 1234.0
    assert _machine(client).profile.rotation_deg == pytest.approx(1.0, abs=0.01)
    assert not [e for e in events if e["code"] == "ALIGNMENT_CLEARED"]


def test_start_is_refused_when_the_sheet_cannot_match(client: TestClient) -> None:
    layout_id = _layout(client)
    _connect(client)
    _align(client)
    job = {"layout_id": layout_id}
    _put_profile(client, {"start_gcode": "G92 X0 Y0"})
    r = client.post(f"{API}/jobs", json=job)
    assert r.status_code == 422 and "起止代码" in r.json()["error"]["message"]
    _put_profile(client, {"start_gcode": "", "workspace_mm": {"x": 210, "y": 297}})

    # Far enough to the right that the writing no longer fits under the pen.
    machine = _machine(client)
    from dataclasses import replace

    fits = machine._alignment
    for away in (replace(fits, offset=(180.0, 0.0)), replace(fits, page_w=182.0, page_h=257.0)):
        machine._alignment = away
        machine._apply_alignment()
        for url, body in (("jobs", job), ("machine/frame", {**job, "page_index": 0})):
            r = client.post(f"{API}/{url}", json=body)
            assert (r.status_code, r.json()["error"]["code"]) == (422, "ALIGNMENT_UNUSABLE"), url
    assert _status(client)["machine_state"] == "IDLE"

    # Changed between compiling and starting: the compiled coordinates no longer apply.
    machine._alignment = fits
    machine._apply_alignment()
    ctx = client.app.state.ctx  # type: ignore[attr-defined]
    compiled = ctx.compile_layout_page(layout_id, 0, *[machine.page_mapping()[0]], alignment=fits)
    client.delete(ALIGN)
    from inkcraft.grbl.controller_types import MachineStateError

    with pytest.raises(MachineStateError, match="对位发生了变化"):
        machine.start_job("j", layout_id, {0: compiled}, [0])


def test_aligned_job_pauses_and_resumes_but_its_zero_is_locked(client: TestClient) -> None:
    layout_id = _layout(client, "永和九年岁在癸丑暮春之初" * 4)
    _connect(client)
    _align(client)
    transport = _machine(client).transport
    transport.speed_multiplier = 20.0
    zero = list(transport._wco)
    sent = _record(client)
    job_id = client.post(f"{API}/jobs", json={"layout_id": layout_id}).json()["job_id"]
    _wait(lambda: len(_pen_down_places(sent)) > 25)
    assert client.post(f"{API}/jobs/{job_id}/pause").status_code == 200
    assert _status(client)["aligned"] is True, "pausing resets GRBL but puts the zero back"
    assert client.post(f"{API}/jobs/{job_id}/pen-change").status_code == 200
    for method, url, body in (
        ("POST", f"{API}/machine/zero", {"axes": ["X", "Y"]}),
        ("POST", f"{API}/machine/raw", {"command": "G92 X0 Y0"}),
        ("POST", f"{API}/machine/raw", {"command": "$100=90"}),
        ("DELETE", ALIGN, None),
    ):
        r = client.request(method, url, json=body)
        assert r.status_code == 409 and "纸张对位" in r.json()["error"]["message"], url
    transport.speed_multiplier = 500.0
    del sent[:]
    assert client.post(f"{API}/jobs/{job_id}/resume").status_code == 200
    _wait(lambda: client.get(f"{API}/jobs/{job_id}").json()["job_state"] == "COMPLETED")
    starts = _expected_starts(client, layout_id)
    assert _pen_down_places(sent)[-1] == pytest.approx(starts[-1], abs=0.002)
    assert transport._wco[:2] == pytest.approx(zero[:2], abs=0.01)


def test_recovery_needs_the_same_kind_of_placement(client: TestClient) -> None:
    layout_id = _layout(client, "永和九年岁在癸丑暮春之初" * 4)
    _connect(client)

    def interrupt() -> str:
        _machine(client).transport.speed_multiplier = 20.0
        sent = _record(client)
        job_id = client.post(f"{API}/jobs", json={"layout_id": layout_id}).json()["job_id"]
        _wait(lambda: len(_pen_down_places(sent)) > 30)
        client.post(f"{API}/machine/estop")
        client.post(f"{API}/machine/unlock")
        _machine(client).transport.speed_multiplier = 200.0
        return job_id

    _align(client)
    job_id = interrupt()
    point = client.get(f"{API}/jobs/current").json()["recoverable"]
    assert point["job_id"] == job_id and point["aligned"] is True
    _zero(client)
    stroke = point["stroke_index"]
    target = {"layout_id": layout_id, "page_index": 0, "stroke_index": stroke}
    for url, body in ((f"jobs/{job_id}/recover", {}), ("machine/move-to-start", target)):
        r = client.post(f"{API}/{url}", json=body)
        assert (r.status_code, r.json()["error"]["code"]) == (409, "ALIGNMENT_REQUIRED")
    _align(client)
    assert client.post(f"{API}/machine/move-to-start", json=target).status_code == 200
    starts = _expected_starts(client, layout_id)
    assert _machine(client).transport._mpos[:2] == pytest.approx(
        [a + b for a, b in zip(starts[stroke], _machine(client).transport._wco)], abs=0.01
    )
    sent = _record(client)
    r = client.post(f"{API}/jobs/{job_id}/recover", json={})
    assert r.status_code == 201, r.text
    _wait(lambda: _pen_down_places(sent))
    assert _pen_down_places(sent)[0] == pytest.approx(starts[stroke], abs=0.002)
    assert not [line for line in sent if line.startswith("G92")]
    client.post(f"{API}/machine/estop")
    client.post(f"{API}/machine/unlock")

    # The other way round: a job written without one must not continue on an aligned sheet.
    _zero(client)
    plain = interrupt()
    assert client.get(f"{API}/jobs/current").json()["recoverable"]["aligned"] is False
    _align(client)
    r = client.post(f"{API}/jobs/{plain}/recover", json={})
    assert (r.status_code, r.json()["error"]["code"]) == (409, "ALIGNMENT_UNEXPECTED")


def test_records_of_a_name_list_share_the_alignment_and_need_it_again(client: TestClient) -> None:
    region = {
        "region_id": "name", "role": "field", "page_scope": "1",
        "x_mm": 60, "y_mm": 60, "width_mm": 60, "height_mm": 14,
    }
    records = [{"row": i + 2, "label": n, "texts": {"name": n}} for i, n in enumerate(["永和", "九年", "和九"])]
    body = {"config": {"regions": [region]}, "columns": {"name": "姓名"}, "records": records, "source_name": "a.csv"}
    r = client.post(f"{API}/layouts/batch", json=body).json()
    _wait(lambda: client.get(f"{API}/tasks/{r['task_id']}").json()["state"] == "done")
    layout_id = r["layout_id"]
    _connect(client)
    _align(client)

    def reach(job: str, state: str) -> None:
        _wait(lambda: client.get(f"{API}/jobs/{job}").json()["job_state"] == state)

    def assert_written(sent: list[str], page: int) -> None:
        down, expected = _pen_down_places(sent), _expected_starts(client, layout_id, page)
        assert len(down) == len(expected)
        assert all(math.dist(a, b) < 0.05 for a, b in zip(down, expected))

    sent = _record(client)
    job_id = client.post(f"{API}/jobs", json={"layout_id": layout_id}).json()["job_id"]
    reach(job_id, "WAIT_PAPER")
    assert_written(sent, 0)
    sent.clear()
    client.post(f"{API}/jobs/{job_id}/paper-ready", json={"page_index": 1})
    reach(job_id, "WAIT_PAPER")
    assert_written(sent, 1)
    client.post(f"{API}/machine/estop")
    client.post(f"{API}/machine/unlock")

    point = client.get(f"{API}/jobs/current").json()["recoverable"]
    assert (point["page_index"], point["stroke_index"], point["aligned"]) == (2, 0, True)
    assert point["record_title"].startswith("第 3 / 3 份「和九」")
    refused = client.post(f"{API}/jobs/{job_id}/recover", json={})
    assert (refused.status_code, refused.json()["error"]["code"]) == (409, "ALIGNMENT_REQUIRED")
    _align(client)
    sent = _record(client)
    again = client.post(f"{API}/jobs/{job_id}/recover", json={}).json()["job_id"]
    reach(again, "COMPLETED")
    assert_written(sent, 2)


def test_databases_from_before_the_alignment_are_upgraded(tmp_path: Path) -> None:
    path = tmp_path / "old.sqlite3"
    db = Database(path)
    db.create_job(job_id="old", layout_id="l", profile_id="p", state="ABORTED", page_indices=[0])
    db.close()
    with sqlite3.connect(path) as conn:
        conn.execute("ALTER TABLE jobs DROP COLUMN aligned")
    for _ in range(2):
        db = Database(path)
        row = db.get_job("old")
        assert row is not None and row["aligned"] is False
        db.close()
