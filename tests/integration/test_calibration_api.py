"""Calibration drawings and step writing against MockGrbl, including interruptions."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
import time
from typing import Any

from fastapi.testclient import TestClient
import pytest

from inkcraft.api.app import create_app
from inkcraft.config import Settings

ROOT = Path(__file__).resolve().parents[2]
API = "/api/v1"
CAL = f"{API}/machine/calibration"
PROFILE = "kx_grbl_stepper_z"


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    settings = Settings(
        root_dir=ROOT, fonts_dir=ROOT / "fonts", data_dir=tmp_path / "data",
        frontend_dist_dir=tmp_path / "no_dist", mock_speed_multiplier=200.0,
    )
    with TestClient(create_app(settings)) as c:
        yield c


def _wait(cond: Any, timeout_s: float = 30.0) -> None:
    deadline = time.monotonic() + timeout_s
    while not cond():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.01)


def _machine(client: TestClient) -> Any:
    return client.app.state.ctx.machine  # type: ignore[attr-defined]


def _state(client: TestClient) -> str:
    return client.get(f"{API}/machine/status").json()["machine_state"]


def _connect(client: TestClient, profile: str = PROFILE) -> None:
    body = {"port": "MOCK", "profile_id": profile, "mock": True}
    assert client.post(f"{API}/machine/connect", json=body).status_code == 200


def _zero(client: TestClient) -> None:
    assert client.post(f"{API}/machine/zero", json={"axes": ["X", "Y"]}).status_code == 200


def _record(client: TestClient) -> list[str]:
    transport = _machine(client).transport
    sent: list[str] = []
    original = transport.send_line
    transport.send_line = lambda line: (sent.append(line), original(line))[1]
    return sent


def _profile(client: TestClient, profile_id: str = PROFILE) -> dict[str, Any]:
    profiles = client.get(f"{API}/machine/profiles").json()["profiles"]
    return next(p for p in profiles if p["profile_id"] == profile_id)


def _draw_lines(client: TestClient) -> dict[str, float]:
    _zero(client)
    r = client.post(f"{CAL}/size/draw", json={})
    assert r.status_code == 200, r.text
    _wait(lambda: _state(client) == "IDLE")
    return client.get(CAL).json()["drawn_lines"]


def test_drawing_needs_a_zero_and_leaves_no_job(client: TestClient) -> None:
    _connect(client)
    for url in ("size/draw", "pen/draw"):
        r = client.post(f"{CAL}/{url}", json={})
        assert r.status_code == 409 and "0 点" in r.json()["error"]["message"]
    _zero(client)
    assert client.post(f"{CAL}/size/draw", json={"horizontal_mm": 185}).status_code == 422
    r = client.post(f"{CAL}/size/draw", json={"horizontal_mm": 150, "vertical_mm": 180})
    assert r.json() == {"machine_state": "FRAMING"}
    status = client.get(f"{API}/machine/status").json()
    assert status["framing_kind"] == "size_lines" and status["job_state"] is None
    assert client.get(CAL).json()["drawn_lines"] is None, "not measurable before it is finished"
    _wait(lambda: _state(client) == "IDLE")
    assert client.get(CAL).json()["drawn_lines"] == {"horizontal_mm": 150.0, "vertical_mm": 180.0}
    assert client.get(f"{API}/jobs/current").json() == {"active": None, "recoverable": None}
    assert _machine(client).transport._mpos == pytest.approx([0.0, 0.0, 0.0], abs=0.01)


def test_steps_are_previewed_written_and_restored(client: TestClient) -> None:
    prof = _profile(client)
    prof["grbl_expected"] = {"$100": 80.0, "$101": 80.0}
    client.put(f"{API}/machine/profiles/{PROFILE}", json=prof)
    _connect(client)
    assert client.post(f"{CAL}/size/preview", json={"horizontal_mm": 180}).status_code == 409
    drawn = _draw_lines(client)
    measured = {"horizontal_mm": drawn["horizontal_mm"] * 0.98, "vertical_mm": drawn["vertical_mm"] + 0.1}
    before = dict(_machine(client).transport.settings)
    fixes = client.post(f"{CAL}/size/preview", json=measured).json()["corrections"]
    assert [(f["key"], f["needed"]) for f in fixes] == [("$100", True), ("$101", False)]
    assert fixes[0]["new_steps"] == pytest.approx(80 / 0.98, abs=1e-3)
    assert _machine(client).transport.settings == before, "a preview writes nothing"
    assert client.post(f"{CAL}/size/preview", json={"horizontal_mm": 100}).status_code == 422

    warnings: list[Any] = []
    bus = client.app.state.ctx.event_bus  # type: ignore[attr-defined]
    publish = bus.publish
    bus.publish = lambda kind, data: (warnings.append(data) if kind == "alarm" else None, publish(kind, data))[1]
    r = client.post(f"{CAL}/size/apply", json=measured).json()
    assert r["steps"] == {"$100": pytest.approx(80 / 0.98, abs=1e-3)}
    assert _machine(client).transport.settings[100] == pytest.approx(80 / 0.98, abs=1e-3)
    assert _machine(client).transport.settings[101] == 80.0
    assert r["profile"]["grbl_expected"] == {"$100": r["steps"]["$100"], "$101": 80.0}
    assert r["profile"]["previous_steps"] == {"$100": 80.0}
    assert not [w for w in warnings if w["code"] == "GRBL_SETTING_MISMATCH"]

    # The same reading must not be applied twice, and nothing may be drawn from the old zero.
    assert client.post(f"{CAL}/size/apply", json=measured).status_code == 409
    assert client.get(f"{API}/machine/status").json()["work_zero"] == "stale"
    assert client.post(f"{CAL}/size/draw", json={}).status_code == 409
    drawn = _draw_lines(client)
    assert client.get(f"{API}/machine/status").json()["work_zero"] == "set"
    r = client.post(f"{CAL}/size/apply", json=drawn)
    assert (r.status_code, r.json()["error"]["code"]) == (422, "NO_CHANGE_NEEDED")

    r = client.post(f"{CAL}/size/restore").json()
    assert r["steps"] == {"$100": 80.0} and r["profile"]["previous_steps"] == {}
    assert _profile(client)["grbl_expected"] == {"$100": 80.0, "$101": 80.0}
    assert client.post(f"{CAL}/size/restore").status_code == 409


def test_unknown_firmware_steps_forbid_writing(client: TestClient) -> None:
    _connect(client)
    drawn = _draw_lines(client)
    machine = _machine(client)
    machine._grbl_settings = {}
    sent = _record(client)
    assert client.post(f"{CAL}/size/apply", json={"horizontal_mm": drawn["horizontal_mm"] - 5}).status_code in (409, 422)
    assert not [line for line in sent if line.startswith("$10")]


def test_a_half_written_correction_keeps_profile_and_firmware_in_step(client: TestClient) -> None:
    prof = _profile(client)
    prof["grbl_expected"] = {"$100": 80.0, "$101": 80.0}
    client.put(f"{API}/machine/profiles/{PROFILE}", json=prof)
    _connect(client)
    drawn = _draw_lines(client)
    machine = _machine(client)
    original = machine.transport.send_line
    machine.transport.send_line = lambda line: (
        machine.transport._emit("error:3") if line.startswith("$101=") else original(line)
    )
    r = client.post(f"{CAL}/size/apply", json={k: v * 0.95 for k, v in drawn.items()})
    assert r.status_code == 422
    firmware = machine.transport.settings
    assert firmware[100] != 80.0 and firmware[101] == 80.0
    saved = _profile(client)
    assert saved["grbl_expected"] == pytest.approx({"$100": firmware[100], "$101": 80.0})
    assert saved["previous_steps"] == {"$100": 80.0, "$101": 80.0}
    assert client.get(f"{API}/machine/status").json()["work_zero"] == "stale"


@pytest.mark.parametrize("command", ["$100=200", "$101=99"])
def test_steps_changed_in_the_console_also_invalidate_the_zero(client: TestClient, command: str) -> None:
    _connect(client, "corexy_servo_a4")
    _zero(client)
    assert client.post(f"{API}/machine/raw", json={"command": command}).status_code == 200
    machine = _machine(client)
    assert machine.get_status_snapshot()["work_zero"] == "stale"
    layout = {"layout_id": "none", "page_index": 0}
    assert client.post(f"{API}/machine/frame", json=layout).status_code == 404
    with pytest.raises(RuntimeError, match="0 点"):
        machine.frame_check([10, 10, 50, 50])
    with pytest.raises(RuntimeError, match="0 点"):
        machine.start_job("job", "ly", {0: None}, [0])
    client.post(f"{API}/machine/raw", json={"command": "G92 X0 Y0"})
    assert machine.get_status_snapshot()["work_zero"] == "set"


def test_pen_trial_choice_is_saved_only_when_confirmed(client: TestClient) -> None:
    _connect(client)
    _zero(client)
    before = _profile(client)
    sent = _record(client)
    assert client.post(f"{CAL}/pen/draw", json={"level_step": 0.1}).status_code == 200
    assert client.get(f"{API}/machine/status").json()["framing_kind"] == "pen_trial"
    assert client.post(f"{CAL}/pen/apply", json={"level_index": 0, "feed_index": 0}).status_code == 409
    _wait(lambda: _state(client) == "IDLE")
    assert _profile(client) == before
    grid = client.get(CAL).json()["drawn_pen_trial"]
    assert grid["levels"] == [4.3, 4.4, 4.5, 4.6, 4.7]
    downs = [float(s.split("Z")[1].split()[0]) for s in sent if s.startswith("G1 Z")]
    assert downs == sorted(downs) and set(downs) == set(grid["levels"])
    assert client.post(f"{CAL}/pen/apply", json={"level_index": 9, "feed_index": 0}).status_code == 422
    saved = client.post(f"{CAL}/pen/apply", json={"level_index": 3, "feed_index": 1}).json()["profile"]
    assert (saved["pen"]["z_down_mm"], saved["feed_draw"]) == (4.6, grid["feeds"][1])
    assert _machine(client).profile.pen.z_down_mm == 4.6 and _profile(client) == saved


@pytest.mark.parametrize("how", ["estop", "alarm", "unplug", "disconnect"])
@pytest.mark.parametrize("what", ["size", "pen"])
def test_interrupted_drawing_never_moves_again_or_counts_as_done(
    client: TestClient, how: str, what: str
) -> None:
    _connect(client)
    _zero(client)
    machine = _machine(client)
    machine.transport.speed_multiplier = 2.0
    sent = _record(client)
    assert client.post(f"{CAL}/{what}/draw", json={}).status_code == 200
    _wait(lambda: any(line.startswith("G1 X") for line in sent) and machine._wpos.x > 1.0)
    worker, transport = machine._worker_thread, machine.transport
    if how == "estop":
        client.post(f"{API}/machine/estop")
    elif how == "alarm":
        transport.inject_alarm(1)
    elif how == "unplug":
        transport.inject_disconnect()
    else:
        client.post(f"{API}/machine/disconnect")
    count = len(sent)
    worker.join(5.0)
    assert not worker.is_alive()
    time.sleep(0.2)
    motion = [s for s in sent[count:] if " X" in s or "Y" in s]
    assert motion == []
    expected = {"estop": "ESTOPPED", "alarm": "ALARM", "unplug": "ERROR", "disconnect": "DISCONNECTED"}
    status = client.get(f"{API}/machine/status").json()
    assert status["machine_state"] == expected[how]
    assert status["work_zero"] == "unknown" and status["framing_kind"] is None
    now = client.get(CAL).json()
    assert now["drawn_lines"] is None and now["drawn_pen_trial"] is None
    if how == "estop":
        client.post(f"{API}/machine/unlock")
        assert client.post(f"{CAL}/{what}/draw", json={}).status_code == 409, "zero was lost"
        assert machine.transport._mpos[2] == pytest.approx(0.0, abs=0.05)


def test_estop_while_the_drawing_is_being_prepared_wins(client: TestClient, monkeypatch: Any) -> None:
    _connect(client)
    _zero(client)
    machine = _machine(client)
    from inkcraft.grbl import controller_calibration as module

    compile_lines = module.compile_size_lines

    def slow(*args: Any) -> list[str]:
        machine.estop()
        return compile_lines(*args)

    monkeypatch.setattr(module, "compile_size_lines", slow)
    sent = _record(client)
    assert client.post(f"{CAL}/size/draw", json={}).status_code == 409
    assert _state(client) == "ESTOPPED" and machine._estop_event.is_set()
    assert not [s for s in sent if " X" in s]
