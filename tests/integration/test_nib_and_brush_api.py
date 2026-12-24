"""Nib offsets and brush trials on MockGrbl. Ink lands where the nib is, not where the machine is."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
import re
import time
from typing import Any

from fastapi.testclient import TestClient
import pytest

from inkcraft.api.app import create_app
from inkcraft.config import Settings

ROOT = Path(__file__).resolve().parents[2]
API = "/api/v1"
CAL = f"{API}/machine/calibration"
Z_PROFILE = "kx_grbl_stepper_z"
# Where each nib sits compared with the black one: right and below, in mm.
NIBS = {"black": (0.0, 0.0), "red": (0.8, -0.4), "blue": (-0.5, 0.6)}


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    settings = Settings(
        root_dir=ROOT, fonts_dir=ROOT / "fonts", data_dir=tmp_path / "data",
        frontend_dist_dir=tmp_path / "no_dist", mock_speed_multiplier=200.0,
    )
    with TestClient(create_app(settings)) as c:
        body = {"port": "MOCK", "profile_id": Z_PROFILE, "mock": True}
        assert c.post(f"{API}/machine/connect", json=body).status_code == 200
        yield c


def _wait(cond: Any, timeout_s: float = 30.0) -> None:
    deadline = time.monotonic() + timeout_s
    while not cond():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.005)


def _machine(client: TestClient) -> Any:
    return client.app.state.ctx.machine  # type: ignore[attr-defined]


def _state(client: TestClient) -> str:
    return client.get(f"{API}/machine/status").json()["machine_state"]


def _ok(response: Any) -> Any:
    assert response.status_code < 300, response.text
    return response.json()


def _zero(client: TestClient) -> None:
    _ok(client.post(f"{API}/machine/zero", json={"axes": ["X", "Y"]}))


def _idle(client: TestClient) -> None:
    _wait(lambda: _state(client) == "IDLE")


def _record(client: TestClient) -> list[str]:
    transport = _machine(client).transport
    sent: list[str] = []
    original = transport.send_line
    transport.send_line = lambda line: (sent.append(line), original(line))[1]
    return sent


def _profile(client: TestClient) -> dict[str, Any]:
    profiles = _ok(client.get(f"{API}/machine/profiles"))["profiles"]
    return next(p for p in profiles if p["profile_id"] == Z_PROFILE)


def _set_profile(client: TestClient, **changes: Any) -> None:
    _ok(client.put(f"{API}/machine/profiles/{Z_PROFILE}", json=_profile(client) | changes))


def _save_offsets(client: TestClient, reference: str = "black") -> None:
    offsets = {k: {"x": v[0], "y": v[1]} for k, v in NIBS.items() if k != reference}
    _ok(client.put(f"{CAL}/nib/offsets", json={"reference_pen_id": reference, "offsets": offsets}))


def _starts(lines: list[str]) -> list[tuple[float, float]]:
    """Where drawing moves begin (machine x, paper y downwards: this machine's +Y points up)."""
    out, pos = [], (0.0, 0.0)
    for line in lines:
        words = {a: float(v) for a, v in re.findall(r"([XY])([-\d.]+)", line)}
        pos = (words.get("X", pos[0]), -words["Y"] if "Y" in words else pos[1])
        if line.startswith("G0 X"):
            out.append(pos)
    return out


def test_scales_need_a_zero_and_crosses_need_scales(client: TestClient) -> None:
    pens = {"pen_ids": list(NIBS)}
    assert client.post(f"{CAL}/nib/scales", json=pens).status_code == 409
    _zero(client)
    assert client.post(f"{CAL}/nib/cross", json={"pen_id": "red"}).status_code == 409
    assert client.post(f"{CAL}/nib/scales", json={"pen_ids": ["red", "red"]}).status_code == 422
    _ok(client.post(f"{CAL}/nib/scales", json=pens))
    assert _ok(client.get(f"{API}/machine/status"))["framing_kind"] == "nib_offsets"
    _idle(client)
    assert _ok(client.get(CAL))["drawn_nib_scales"] == {"pen_ids": list(NIBS), "crossed": [], "checked": []}
    assert client.post(f"{CAL}/nib/cross", json={"pen_id": "black"}).status_code == 422
    _ok(client.post(f"{CAL}/nib/cross", json={"pen_id": "red"}))
    _idle(client)
    assert _ok(client.get(CAL))["drawn_nib_scales"]["crossed"] == ["red"]
    assert _ok(client.get(f"{API}/jobs/current")) == {"active": None, "recoverable": None}
    _zero(client)
    assert _ok(client.get(CAL))["drawn_nib_scales"] is None, "a new zero is another place"


def test_the_check_cross_lands_on_its_scale(client: TestClient) -> None:
    _zero(client)
    _ok(client.post(f"{CAL}/nib/scales", json={"pen_ids": list(NIBS)}))
    _idle(client)
    sent = _record(client)

    def cross(check: bool) -> tuple[float, float]:
        sent.clear()
        _ok(client.post(f"{CAL}/nib/cross", json={"pen_id": "blue", "check": check}))
        _idle(client)
        horizontal, vertical = _starts(sent)[:2]
        dx, dy = NIBS["blue"]
        return vertical[0] + dx, horizontal[1] + dy  # where the ink of the nib crosses

    measured = cross(False)
    # Third pen: second column, whose scale is centred 34 mm from the corner, 18 mm down.
    assert measured == pytest.approx((34 + NIBS["blue"][0], 18 + NIBS["blue"][1]))
    _save_offsets(client)
    assert cross(True) == pytest.approx((34.0, 34.0))


def test_saving_converts_to_another_reference(client: TestClient) -> None:
    _save_offsets(client)
    stored = _profile(client)["pen_offsets_mm"]
    assert stored == {"black": {"x": 0, "y": 0}, "red": {"x": 0.8, "y": -0.4}, "blue": {"x": -0.5, "y": 0.6}}
    body = {"reference_pen_id": "red", "offsets": {"black": {"x": -0.7, "y": 0.4}}}
    _ok(client.put(f"{CAL}/nib/offsets", json=body))
    stored = _profile(client)["pen_offsets_mm"]
    assert stored["black"] == {"x": -0.7, "y": 0.4} and stored["red"] == {"x": 0, "y": 0}
    assert stored["blue"] == {"x": -1.3, "y": 1.0}
    _ok(client.put(f"{CAL}/nib/offsets", json={"reference_pen_id": "green", "offsets": {"black": {"x": 1, "y": 0}}}))
    assert set(_profile(client)["pen_offsets_mm"]) == {"green", "black"}, "nothing relates red to green"
    for bad in (11, None):
        body = {"reference_pen_id": "black", "offsets": {"red": {"x": bad, "y": 0}}}
        assert client.put(f"{CAL}/nib/offsets", json=body).status_code == 422


def _two_colour_layout(client: TestClient) -> str:
    doc = _ok(client.post(f"{API}/documents/text", json={"title": "t", "text": "永和九年"}))
    region = {"region_id": "n", "text": "永和", "pen_id": "red", "x_mm": 120, "y_mm": 5, "width_mm": 60}
    config = {"ink": {"enabled": True}, "regions": [region]}
    body = {"doc_id": doc["doc_id"], "config": config}
    layout_id = str(_ok(client.post(f"{API}/layouts", json=body))["layout_id"])
    _wait(lambda: client.get(f"{API}/layouts/{layout_id}").status_code == 200)
    runs = _ok(client.get(f"{API}/layouts/{layout_id}"))["pages"][0]["pen_runs"]
    assert [r["pen"] for r in runs] == [0, 1]
    return layout_id


def _compiled(client: TestClient) -> Any:
    return _machine(client)._job.compiled_pages[0]


def _run_job(client: TestClient, layout_id: str) -> Any:
    _ok(client.post(f"{API}/jobs", json={"layout_id": layout_id, "page_indices": [0]}))
    compiled = _compiled(client)
    _wait(lambda: _state(client) == "PEN_CHANGE")
    _ok(client.post(f"{API}/jobs/{_machine(client)._job.job_id}/resume"))
    _idle(client)
    return compiled


def _shift(plain: Any, moved: Any, pen: int) -> tuple[float, float]:
    """How far on the paper (right, down) the strokes of ``pen`` were moved."""
    run = next(r for r in plain.pen_runs if r.pen == pen)
    (x0, y0), (x1, y1) = (c.stroke_start_xy[run.first_stroke] for c in (plain, moved))
    return round(x1 - x0, 3), round(-(y1 - y0), 3)


@pytest.mark.parametrize("auto_zero", [False, True])
def test_every_colour_of_a_job_meets_the_others(client: TestClient, auto_zero: bool) -> None:
    _set_profile(client, auto_zero_on_start=auto_zero)
    layout_id = _two_colour_layout(client)
    _zero(client)
    plain = _run_job(client, layout_id)
    _save_offsets(client)
    _zero(client)
    moved = _run_job(client, layout_id)
    # Black (pen 0) comes first and has set the zero.
    assert _shift(plain, moved, 0) == (0, 0)
    assert _shift(plain, moved, 1) == (-0.8, 0.4)
    assert plain.pen_shifts == {} and plain.lines != moved.lines


def test_an_interrupted_job_goes_on_with_a_zero_set_by_the_other_pen(client: TestClient) -> None:
    _save_offsets(client)
    _set_profile(client, auto_zero_on_start=False)
    layout_id = _two_colour_layout(client)
    _zero(client)
    _ok(client.post(f"{API}/jobs", json={"layout_id": layout_id, "page_indices": [0]}))
    first = _compiled(client)
    _wait(lambda: _state(client) == "PEN_CHANGE")
    _ok(client.post(f"{API}/machine/estop"))
    _wait(lambda: _state(client) == "ESTOPPED")
    _ok(client.post(f"{API}/machine/unlock"))
    _idle(client)
    # The operator puts in the red pen, as told, and sets the zero with it.
    _zero(client)
    point = _ok(client.get(f"{API}/jobs/current"))["recoverable"]
    assert point["pen"]["pen_id"] == "red"
    target = {"layout_id": layout_id, "page_index": 0, "stroke_index": point["stroke_index"]}
    _ok(client.post(f"{API}/machine/move-to-start", json=target))
    _ok(client.post(f"{API}/jobs/{point['job_id']}/recover", json={}))
    second = _compiled(client)
    stroke = point["stroke_index"]
    red = NIBS["red"]
    (x1, y1), (x2, y2) = first.stroke_start_xy[stroke], second.stroke_start_xy[stroke]
    # The red nib on the corner puts the machine 0.8 mm left and 0.4 mm below of the first zero.
    assert (x1, y1) == pytest.approx((x2 - red[0], y2 + red[1]), abs=0.002)
    _idle(client)


def test_a_zero_keeps_its_pen_for_the_next_job(client: TestClient) -> None:
    machine = _machine(client)
    _save_offsets(client)
    _set_profile(client, auto_zero_on_start=False)
    _zero(client)
    assert machine.zero_pen_id("red") == "red"
    _run_job(client, _two_colour_layout(client))
    assert machine.zero_pen_id("red") == "black", "the zero was set before the first job, with black"
    assert machine.zero_pen_id("red", auto_zero=True) == "red"
    _zero(client)
    assert machine.zero_pen_id("red") == "red"


def test_the_shown_pen_position_is_that_of_the_nib(client: TestClient) -> None:
    _save_offsets(client)
    _set_profile(client, auto_zero_on_start=False)
    layout_id = _two_colour_layout(client)
    _zero(client)
    _ok(client.post(f"{API}/jobs", json={"layout_id": layout_id, "page_indices": [0]}))
    machine = _machine(client)
    _wait(lambda: _state(client) == "PEN_CHANGE")
    before = machine._machine_to_page(50.0, -50.0)
    machine._job.loaded_pen = 1
    after = machine._machine_to_page(50.0, -50.0)
    assert (after[0] - before[0], after[1] - before[1]) == pytest.approx((0.8, -0.4))
    _ok(client.post(f"{API}/jobs/{machine._job.job_id}/abort"))


def test_out_of_travel_after_compensation_is_refused() -> None:
    from inkcraft.api.schemas import ComposedPage, MachineProfile, StrokeItem
    from inkcraft.gcode.compiler import compile_page_gcode
    from inkcraft.gcode.optimizer import WorkspaceBoundsError

    page = ComposedPage(
        page_index=0, width_mm=210, height_mm=297, strokes=[StrokeItem(id=0, pts=[0.5, 20, 9, 20], pen=1)]
    )
    compile_page_gcode(page, MachineProfile(), pen_shifts={1: (-1.0, 0.0)})
    with pytest.raises(WorkspaceBoundsError, match="笔尖偏移"):
        compile_page_gcode(page, MachineProfile(), pen_shifts={1: (-3.0, 0.0)})


def test_brush_rows_are_drawn_and_one_is_saved(client: TestClient) -> None:
    brush = {"enabled": False, "start_lift_mm": 0.4, "end_lift_mm": 1.4, "turn_press_mm": 0.2, "ramp_mm": 1.5}
    assert client.post(f"{CAL}/brush/draw", json={"brush": brush}).status_code == 409, "no zero yet"
    assert client.post(f"{CAL}/brush/apply", json={"level_index": 0}).status_code == 409
    _zero(client)
    assert _ok(client.get(CAL))["brush_range"] == {"lift_max_mm": 1.8, "press_max_mm": 0.45}
    sent = _record(client)
    _ok(client.post(f"{CAL}/brush/draw", json={"brush": brush}))
    _idle(client)
    heights = {float(z) for line in sent for z in re.findall(r" Z([-\d.]+)", line)}
    assert min(heights - {0.0}) == pytest.approx(4.5 - 1.8) and max(heights) == pytest.approx(4.5 + 0.3)
    rows = _ok(client.get(CAL))["drawn_brush_trial"]
    assert [r["end_lift_mm"] for r in rows] == [0.7, 1.4, 1.8] and all(r["enabled"] for r in rows)
    assert not _profile(client)["pen"]["brush"]["enabled"], "a trial saves nothing"
    assert client.post(f"{CAL}/brush/apply", json={"level_index": 3}).status_code == 422
    saved = _ok(client.post(f"{CAL}/brush/apply", json={"level_index": 0}))["profile"]
    assert saved["pen"]["brush"] == rows[0] == _profile(client)["pen"]["brush"]


def test_brush_trial_needs_a_z_axis(client: TestClient) -> None:
    pen = _profile(client)["pen"] | {"mode": "servo"}
    _set_profile(client, pen=pen)
    _zero(client)
    assert _ok(client.get(CAL))["brush_range"] is None
    assert client.post(f"{CAL}/brush/draw", json={"brush": {}}).status_code == 422


@pytest.mark.parametrize("z_offset", [False, True])
def test_estop_in_a_brush_trial_lifts_without_passing_the_upper_stop(client: TestClient, z_offset: bool) -> None:
    machine = _machine(client)
    machine.transport.speed_multiplier = 3.0
    if z_offset:
        _ok(client.post(f"{API}/machine/raw", json={"command": "G92 Z0.5"}))
    top = machine.transport._mpos[2]
    _zero(client)
    brush = {"start_lift_mm": 1.8, "end_lift_mm": 1.8, "turn_press_mm": 0.0, "ramp_mm": 5.0}
    _ok(client.post(f"{CAL}/brush/draw", json={"brush": brush}))
    _wait(lambda: machine._pen_state == "down" and 2.5 < machine._wpos.z < 3.6)
    _ok(client.post(f"{API}/machine/estop"))
    time.sleep(0.6)
    z = machine.transport._mpos[2]
    assert _state(client) == "ESTOPPED"
    # On this machine a smaller Z is higher. "Down" would be 4.5 (4.0 with the offset).
    assert top - 1.0 <= z <= top + 2.0


def test_writing_with_brush_pauses_and_resumes(client: TestClient) -> None:
    pen = _profile(client)["pen"] | {
        "brush": {"enabled": True, "start_lift_mm": 0.5, "end_lift_mm": 1.0, "turn_press_mm": 0.2, "ramp_mm": 1.5}
    }
    _set_profile(client, pen=pen)
    layout_id = _two_colour_layout(client)
    machine = _machine(client)
    machine.transport.speed_multiplier = 15.0
    _ok(client.post(f"{API}/jobs", json={"layout_id": layout_id, "page_indices": [0]}))
    job_id = machine._job.job_id
    compiled = _compiled(client)
    assert any(re.search(r"X.* Z", line) for line in compiled.lines)
    _wait(lambda: machine._streamer.last_acked_line > 20)
    _ok(client.post(f"{API}/jobs/{job_id}/pause"))
    _wait(lambda: _state(client) in ("PAUSED", "PEN_CHANGE"))
    assert machine.transport._mpos[2] == pytest.approx(0.0, abs=0.01), "lifted"
    machine.transport.speed_multiplier = 200.0
    _ok(client.post(f"{API}/jobs/{job_id}/resume"))
    _wait(lambda: _state(client) == "PEN_CHANGE")
    _ok(client.post(f"{API}/jobs/{job_id}/resume"))
    _idle(client)
    assert _ok(client.get(f"{API}/jobs/{job_id}"))["job_state"] == "COMPLETED"


@pytest.mark.parametrize("stopped_at", [2, 9])
def test_a_queued_document_with_everything_on_survives_an_estop(client: TestClient, stopped_at: int) -> None:
    """Queue, two colours, nib offsets and brush together: every stroke is written, each in its place."""
    pen = _profile(client)["pen"] | {
        "brush": {"enabled": True, "start_lift_mm": 0.5, "end_lift_mm": 1.0, "turn_press_mm": 0.2, "ramp_mm": 1.5}
    }
    _save_offsets(client)
    _set_profile(client, pen=pen, auto_zero_on_start=False)
    layout_id = _two_colour_layout(client)
    for _ in range(2):
        queue = _ok(client.post(f"{API}/queue", json={"layout_id": layout_id, "page_indices": [0]}))
    machine = _machine(client)
    _zero(client)
    sent = _record(client)
    machine.transport.speed_multiplier = 20.0
    job_id = _ok(client.post(f"{API}/queue/{queue['items'][0]['item_id']}/start"))["job_id"]
    whole = _compiled(client)
    _wait(
        lambda: ((_ok(client.get(f"{API}/jobs/{job_id}"))["progress"] or {}).get("stroke_index") or 0) >= stopped_at
    )
    _ok(client.post(f"{API}/machine/estop"))
    assert _state(client) == "ESTOPPED"
    before = _starts(sent)
    _ok(client.post(f"{API}/machine/unlock"))
    _idle(client)
    machine.transport.speed_multiplier = 200.0
    _zero(client)

    point = _ok(client.get(f"{API}/jobs/current"))["recoverable"]
    assert point["pen"]["pen_id"] == "black" and 0 < point["stroke_index"] <= len(before)
    sent.clear()
    _ok(client.post(f"{API}/jobs/{job_id}/recover", json={}))
    _wait(lambda: _state(client) == "PEN_CHANGE")
    _ok(client.post(f"{API}/jobs/{machine._job.job_id}/resume"))
    _idle(client)

    expected = [(round(x, 2), round(-y, 2)) for x, y in whole.stroke_start_xy.values()]
    after = {(round(x, 2), round(y, 2)) for x, y in _starts(sent)}
    assert set(expected[point["stroke_index"]:]) <= after
    assert not set(expected[: point["stroke_index"]]) & after, "nothing is written twice"
    assert [i["status"] for i in _ok(client.get(f"{API}/queue"))["items"]] == ["done", "waiting"]
