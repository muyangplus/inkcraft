"""Pen changes of multi-colour jobs on MockGrbl: no stroke may ever be drawn with the wrong pen."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
import re
import time
from typing import Any, Iterator

from fastapi.testclient import TestClient
import pytest

from inkcraft.api.app import create_app
from inkcraft.api.schemas import ComposedPage, MachineProfile, PenConfig, StrokeItem, Vec2
from inkcraft.config import Settings
from inkcraft.core.db import Database
from inkcraft.core.events import EventBus
from inkcraft.gcode.compiler import compile_page_gcode
from inkcraft.grbl.controller import MachineController, MachineState

ROOT = Path(__file__).resolve().parents[2]
API = "/api/v1"
PENS = [
    {"index": 0, "pen_id": "k", "name": "黑色", "color": "#1A1A1A"},
    {"index": 1, "pen_id": "r", "name": "红色", "color": "#C62828"},
]
# The pen-change position is far away, so that a job can be caught on its way there.
PROFILE = MachineProfile(
    pen=PenConfig(dwell_ms=0), pen_change_pos_mm=Vec2(x=200.0, y=290.0), feed_draw=3000, feed_travel=3000
)


def _wait(cond: Callable[[], Any], timeout_s: float = 30.0) -> Any:
    deadline = time.monotonic() + timeout_s
    while True:
        value = cond()
        if value:
            return value
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.003)


def _page(index: int, order: tuple[int, ...] = (0, 1), per_pen: int = 4) -> ComposedPage:
    """Pen 0 writes left of x=100 and pen 1 right of it."""
    strokes = [
        StrokeItem(id=0, pts=[x, 20.0 + 10 * i, x + 20.0, 20.0 + 10 * i], pen=pen)
        for pen in order
        for x in [20.0 + 100.0 * pen]
        for i in range(per_pen)
    ]
    return ComposedPage(page_index=index, width_mm=210, height_mm=297, strokes=strokes)


class Desk:
    """The operator: changes the pen only when asked, and watches which one touches the paper."""

    def __init__(self, ctrl: MachineController, db: Database, bus: EventBus) -> None:
        self.ctrl, self.db = ctrl, db
        self.holder: int | None = None
        self.drawn: list[tuple[int, int, float]] = []  # pen in the holder, page, y
        self.events: list[dict[str, Any]] = []
        publish = bus.publish

        def spy(kind: str, data: dict[str, Any]) -> None:
            if kind == "job.event":
                self.events.append(data)
            publish(kind, data)

        bus.publish = spy  # type: ignore[method-assign]
        self.watch()

    def watch(self) -> None:
        transport = self.ctrl.transport
        assert transport is not None
        original = transport.send_line

        def send(line: str) -> None:
            m = re.match(r"G1 X([\d.]+) Y([\d.]+)", line)
            if m:
                assert self.holder == (1 if float(m[1]) > 100 else 0), f"wrong pen for {line}"
                self.drawn.append((self.holder, self.ctrl._job.current_page_index, float(m[2])))  # type: ignore[union-attr]
            original(line)

        transport.send_line = send  # type: ignore[method-assign]

    def start(self, pages: list[ComposedPage], stroke: int | None = None, *, duplex: bool = False) -> None:
        """``pages`` in writing order."""
        compiled = {p.page_index: compile_page_gcode(p, PROFILE) for p in pages}
        first = compiled[pages[0].page_index].run_at(stroke or 0)
        assert first is not None
        self.holder = first.pen
        self.ctrl.start_job(
            f"j{time.monotonic_ns()}", "ly", compiled, [p.page_index for p in pages], pages[0].page_index,
            recover_from_stroke=stroke, pens=PENS, duplex=duplex,
        )

    def state(self) -> MachineState:
        return self.ctrl.machine_state

    def reach(self, state: MachineState) -> dict[str, Any]:
        _wait(lambda: self.state() == state)
        return self.ctrl.get_active_job_snapshot() or {}

    def told(self, event: str) -> dict[str, Any]:
        """The first such event; it is sent a moment after the state changes."""
        return _wait(lambda: next((e for e in self.events if e["event"] == event), None))

    def put_in(self, snapshot: dict[str, Any]) -> None:
        self.holder = snapshot["pen"]["index"]

    def speed(self, multiplier: float) -> None:
        self.ctrl.transport.speed_multiplier = multiplier  # type: ignore[union-attr]

    def page_y(self) -> float:
        with self.ctrl._state_lock:
            return self.ctrl._wpos.y


@pytest.fixture
def desk(tmp_path: Path) -> Iterator[Desk]:
    db, bus = Database(tmp_path / "app.db"), EventBus()
    ctrl = MachineController(bus, db, mock_speed_multiplier=60.0)
    ctrl.connect("MOCK", 115200, PROFILE, mock=True)
    yield Desk(ctrl, db, bus)
    ctrl.disconnect()
    db.close()


def _catch_on_the_way_to_the_change(desk: Desk) -> None:
    """Slow down and stop while the pen travels from the last stroke to the pen-change position."""
    _wait(lambda: 45.0 < desk.page_y() and desk.state() == MachineState.RUNNING)
    desk.speed(3.0)
    _wait(lambda: 80.0 < desk.page_y())
    assert desk.state() == MachineState.RUNNING


def test_one_page_with_two_pens(desk: Desk) -> None:
    desk.start([_page(0)])
    snap = desk.reach(MachineState.PEN_CHANGE)
    assert (snap["job_state"], snap["pen"], snap["pen_change"]) == ("PEN_CHANGE", PENS[1], True)
    assert len(desk.drawn) == 4, "the second pen must not start by itself"
    point = desk.db.get_latest_checkpoint(snap["job_id"])
    assert point is not None and point["stroke_index"] == 4
    event = desk.told("pen_change_ready")
    assert event["pen"] == PENS[1] and "红色" in event["message"]

    desk.put_in(snap)
    desk.ctrl.resume_job()
    desk.reach(MachineState.IDLE)
    assert [p for p, _, _ in desk.drawn] == [0] * 4 + [1] * 4
    desk.told("job_done")
    assert [e["event"] for e in desk.events].count("pen_change_ready") == 1
    assert desk.db.get_job(snap["job_id"])["job_state"] == "COMPLETED"  # type: ignore[index]


def test_two_pages_keep_the_pen_over_the_paper_change(desk: Desk) -> None:
    desk.start([_page(0), _page(1, (1, 0))])
    desk.put_in(desk.reach(MachineState.PEN_CHANGE))
    desk.ctrl.resume_job()
    snap = desk.reach(MachineState.PAPER_CHANGE)
    assert (snap["pen"], snap["pen_change"]) == (PENS[1], False)
    desk.ctrl.paper_ready(None, 1)
    snap = desk.reach(MachineState.PEN_CHANGE)
    assert (snap["current_page_index"], snap["pen"]) == (1, PENS[0])
    desk.put_in(snap)
    desk.ctrl.resume_job()
    desk.reach(MachineState.IDLE)
    assert [(pen, page) for pen, page, _ in desk.drawn] == [(0, 0)] * 4 + [(1, 0)] * 4 + [(1, 1)] * 4 + [(0, 1)] * 4


def test_a_pen_change_due_with_the_paper_change_is_asked_for_once(desk: Desk) -> None:
    desk.start([_page(0, (0,)), _page(1, (1,))])
    snap = desk.reach(MachineState.PAPER_CHANGE)
    assert (snap["pen"], snap["pen_change"]) == (PENS[1], True)
    event = desk.told("paper_change_required")
    assert event["pen_change"] and "红色" in event["message"]
    desk.put_in(snap)
    desk.ctrl.paper_ready(None, 1)
    desk.reach(MachineState.IDLE)
    assert [e["event"] for e in desk.events].count("pen_change_ready") == 0


def _write_all(desk: Desk) -> list[tuple[str, int, int, bool]]:
    """Do whatever is asked until the job is done; returns state, page, pen and whether it is a change."""
    asked = []
    while desk.state() != MachineState.IDLE:
        if desk.state() not in (MachineState.PEN_CHANGE, MachineState.PAPER_CHANGE):
            time.sleep(0.003)
            continue
        snap = desk.ctrl.get_active_job_snapshot() or {}
        paper = desk.state() == MachineState.PAPER_CHANGE
        page = snap["next_page_index"] if paper else snap["current_page_index"]
        asked.append(("paper" if paper else "pen", page, snap["pen"]["index"], snap["pen_change"]))
        desk.put_in(snap)
        desk.ctrl.paper_ready(None, page) if paper else desk.ctrl.resume_job()
    return asked


def test_duplex_asks_for_the_pen_of_the_page_written_next(desk: Desk) -> None:
    """Layouts reverse the pens of every second page, which saves changes only in page order."""
    pages = [_page(i, (1, 0) if i % 2 else (0, 1)) for i in range(4)]
    desk.start([pages[i] for i in (0, 2, 1, 3)], duplex=True)
    assert _write_all(desk) == [
        ("pen", 0, 1, True), ("paper", 2, 0, True), ("pen", 2, 1, True),
        ("paper", 1, 1, False), ("pen", 1, 0, True), ("paper", 3, 1, True), ("pen", 3, 0, True),
    ]
    assert len(desk.drawn) == 32


def test_turning_over_and_changing_the_pen_is_one_prompt(desk: Desk) -> None:
    desk.start([_page(0, (0,)), _page(1, (1,))], duplex=True)
    snap = desk.reach(MachineState.PAPER_CHANGE)
    assert snap["next_sheet"]["flip"] and (snap["pen"], snap["pen_change"]) == (PENS[1], True)
    event = desk.told("paper_change_required")
    assert event["sheet"]["flip"] and event["pen_change"]
    assert "翻面" in event["message"] and "红色" in event["message"]
    desk.put_in(snap)
    desk.ctrl.paper_ready(None, 1)
    desk.reach(MachineState.IDLE)
    assert [e["event"] for e in desk.events].count("pen_change_ready") == 0


def test_pausing_on_the_way_to_the_change_never_draws_with_the_old_pen(desk: Desk) -> None:
    desk.start([_page(0)])
    _catch_on_the_way_to_the_change(desk)
    desk.ctrl.pause_job()
    snap = desk.ctrl.get_active_job_snapshot()
    assert snap is not None and snap["job_state"] == "PAUSED"
    desk.speed(60.0)
    desk.ctrl.resume_job()
    desk.put_in(desk.reach(MachineState.PEN_CHANGE))
    desk.ctrl.resume_job()
    desk.reach(MachineState.IDLE)
    assert {(p, y) for p, _, y in desk.drawn} == {(p, y) for p in (0, 1) for y in (20.0, 30.0, 40.0, 50.0)}


def test_continuing_at_a_stroke_of_another_pen_goes_to_the_change_first(desk: Desk) -> None:
    """The pause found the last stroke finished: the breakpoint already belongs to the next pen."""
    desk.start([_page(0)])
    _catch_on_the_way_to_the_change(desk)
    desk.ctrl.pause_job()
    job = desk.ctrl._job
    assert job is not None
    job.resume_stroke_idx, job.resume_line_idx = 4, job.current_compiled.stroke_to_line[4]
    drawn = len(desk.drawn)
    desk.speed(60.0)
    assert desk.ctrl.resume_job()["machine_state"] == "PEN_CHANGE"
    snap = desk.reach(MachineState.PEN_CHANGE)
    assert (snap["pen"], snap["pen_change"], len(desk.drawn)) == (PENS[1], True, drawn)
    desk.put_in(snap)
    desk.ctrl.resume_job()
    desk.reach(MachineState.IDLE)


def test_replacing_an_empty_pen_keeps_the_colour(desk: Desk) -> None:
    desk.start([_page(0)])
    _wait(lambda: desk.page_y() > 25.0)
    desk.ctrl.enter_pen_change()
    snap = desk.reach(MachineState.PEN_CHANGE)
    assert (snap["pen"], snap["pen_change"]) == (PENS[0], False)
    desk.ctrl.resume_job()
    snap = _wait(lambda: (s := desk.ctrl.get_active_job_snapshot()) and s["pen_change"] and s)
    desk.put_in(snap)
    desk.ctrl.resume_job()
    desk.reach(MachineState.IDLE)


def _interrupted_at(desk: Desk) -> int:
    [job_id] = {e["job_id"] for e in desk.events}
    point = desk.db.get_latest_checkpoint(job_id)
    assert point is not None
    return int(point["stroke_index"])


def test_estop_while_waiting_for_the_pen_recovers_with_the_next_pen(desk: Desk) -> None:
    desk.start([_page(0)])
    desk.reach(MachineState.PEN_CHANGE)
    desk.ctrl.estop()
    sent = len(desk.drawn)
    with pytest.raises(Exception, match="Cannot resume"):
        desk.ctrl.resume_job()
    assert desk.state() == MachineState.ESTOPPED and len(desk.drawn) == sent
    stroke = _interrupted_at(desk)
    assert stroke == 4
    desk.ctrl.unlock()
    desk.ctrl.zero()
    desk.start([_page(0)], stroke)
    assert desk.holder == 1
    desk.reach(MachineState.IDLE)
    assert [p for p, _, _ in desk.drawn] == [0] * 4 + [1] * 4


@pytest.mark.parametrize("stop", ["abort_job", "estop", "disconnect"])
def test_interrupting_the_second_pen_keeps_a_breakpoint_of_that_pen(desk: Desk, stop: str) -> None:
    page = _page(0, per_pen=8)
    desk.start([page])
    desk.put_in(desk.reach(MachineState.PEN_CHANGE))
    desk.speed(8.0)
    desk.ctrl.resume_job()
    _wait(lambda: 25.0 < desk.page_y() < 60.0 and desk.state() == MachineState.RUNNING)
    getattr(desk.ctrl, stop)()
    stroke = _interrupted_at(desk)
    run = compile_page_gcode(page, PROFILE).run_at(stroke)
    assert run is not None and run.pen == 1 and 8 <= stroke < 16


# --- through the API -------------------------------------------------------


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    settings = Settings(
        root_dir=ROOT, fonts_dir=ROOT / "fonts", data_dir=tmp_path / "data",
        frontend_dist_dir=tmp_path / "no_dist", mock_speed_multiplier=200.0,
    )
    with TestClient(create_app(settings)) as c:
        yield c


def test_the_workbench_learns_which_pen_to_put_in(client: TestClient) -> None:
    doc = client.post(f"{API}/documents/text", json={"title": "t", "text": "永和九年"}).json()
    region = {"region_id": "n", "text": "永和", "pen_id": "red", "x_mm": 120, "y_mm": 5, "width_mm": 60}
    body = {"doc_id": doc["doc_id"], "config": {"ink": {"enabled": True}, "regions": [region]}}
    r = client.post(f"{API}/layouts", json=body).json()
    _wait(lambda: client.get(f"{API}/tasks/{r['task_id']}").json()["state"] == "done")
    layout_id = r["layout_id"]
    runs = client.get(f"{API}/layouts/{layout_id}").json()["pages"][0]["pen_runs"]
    assert [x["pen"] for x in runs] == [0, 1]
    paths = client.get(f"{API}/layouts/{layout_id}/pages/0/paths?format=f32")
    assert paths.headers["X-Pen-Runs"] == ",".join(f"{x['pen']}:{x['strokes']}" for x in runs)
    gcode = client.get(f"{API}/layouts/{layout_id}/pages/0/gcode").text
    assert gcode.splitlines().count("M0") == 1 and gcode.isascii()

    client.post(f"{API}/machine/connect", json={"port": "MOCK", "mock": True})
    job_id = client.post(f"{API}/jobs", json={"layout_id": layout_id}).json()["job_id"]
    active = _wait(lambda: (a := client.get(f"{API}/jobs/current").json()["active"]) and a["pen_change"] and a)
    assert (active["job_state"], active["pen"]["name"]) == ("PEN_CHANGE", "红色")

    client.post(f"{API}/machine/estop")
    point = client.get(f"{API}/jobs/current").json()["recoverable"]
    assert point["pen"]["name"] == "红色"
    assert [x["pen"]["name"] for x in point["pen_runs"]] == ["黑色", "红色"]
    assert point["pen_runs"][1]["first_stroke"] == point["stroke_index"]
    client.post(f"{API}/machine/unlock")
    client.post(f"{API}/machine/zero", json={"axes": ["X", "Y"]})
    again = client.post(f"{API}/jobs/{job_id}/recover", json={}).json()["job_id"]
    _wait(lambda: client.get(f"{API}/jobs/{again}").json()["job_state"] == "COMPLETED")


def test_duplicate_pens_are_rejected(client: TestClient) -> None:
    pens = [{"pen_id": "a"}, {"pen_id": "a"}]
    r = client.post(f"{API}/layouts", json={"doc_id": "doc_demo", "config": {"ink": {"pens": pens}}})
    assert r.status_code == 422
