"""Interruptions at awkward moments: E-Stop, alarms and lost links must never be papered over."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path
import threading
import time
from typing import Any

import pytest

from inkcraft.api.schemas import (
    ComposedPage,
    JobState,
    MachineProfile,
    MachineState,
    PenConfig,
    StrokeItem,
)
from inkcraft.core.db import Database
from inkcraft.core.events import EventBus
from inkcraft.gcode.compiler import CompiledGcode, compile_page_gcode
from inkcraft.grbl import controller_calibration, controller_motion
from inkcraft.grbl.controller import MachineController
from inkcraft.grbl.controller_types import MachineStateError
from inkcraft.grbl.resume import locate_resume_point

SERVO = MachineProfile(profile_id="servo")
Z_PEN = PenConfig(mode="z", dwell_ms=0, down_delay_ms=0, up_delay_ms=0, z_up_mm=0.0, z_down_mm=4.5)
STEPPER = MachineProfile(profile_id="z", pen=Z_PEN, feed_draw=600.0)


def _page(strokes: list[list[float]], profile: MachineProfile = SERVO) -> CompiledGcode:
    page = ComposedPage(
        page_index=0,
        width_mm=210.0,
        height_mm=297.0,
        strokes=[StrokeItem(id=i, kind="text", pts=pts) for i, pts in enumerate(strokes)],
    )
    return compile_page_gcode(page, profile)


def _bars(count: int, length: float = 1.0, profile: MachineProfile = SERVO) -> CompiledGcode:
    return _page([[10.0 + i * 2.0, 10.0, 10.0 + i * 2.0, 10.0 + length] for i in range(count)], profile)


def _wait(cond: Callable[[], Any], timeout_s: float = 15.0) -> None:
    deadline = time.monotonic() + timeout_s
    while not cond():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.005)


@pytest.fixture
def db(tmp_path: Path) -> Iterator[Database]:
    database = Database(tmp_path / "app.db")
    yield database
    database.close()


@pytest.fixture
def make(db: Database) -> Iterator[Callable[..., MachineController]]:
    made: list[MachineController] = []

    def build(profile: MachineProfile = SERVO, speed: float = 20.0) -> MachineController:
        ctrl = MachineController(EventBus(), db, mock_speed_multiplier=speed)
        ctrl.connect("MOCK", 115200, profile, mock=True)
        made.append(ctrl)
        return ctrl

    yield build
    for ctrl in made:
        ctrl.disconnect()


def _swallow(ctrl: MachineController, command: str) -> tuple[threading.Event, list[str]]:
    """Make GRBL never answer ``command``, as during a long homing cycle; record what follows."""
    transport = ctrl.transport
    assert transport is not None
    original = transport.send_line
    seen = threading.Event()
    after: list[str] = []

    def send(line: str) -> None:
        if seen.is_set():
            after.append(line)
        if line == command:
            seen.set()
            return
        original(line)

    transport.send_line = send  # type: ignore[method-assign]
    return seen, after


@pytest.mark.parametrize(
    ("action", "command"),
    [(lambda c: c.home(), "$H"), (lambda c: c.unlock(), "$X")],
    ids=["home", "unlock"],
)
def test_estop_wins_over_the_operation_it_interrupts(
    make: Callable[..., MachineController], action: Callable[[MachineController], Any], command: str
) -> None:
    ctrl = make()
    seen, after = _swallow(ctrl, command)
    worker = threading.Thread(target=lambda: action(ctrl))
    worker.start()
    assert seen.wait(3.0)
    ctrl.estop()
    worker.join(5.0)
    assert ctrl.machine_state == MachineState.ESTOPPED
    assert after == [], "nothing may be sent once the machine is stopped"


def test_estop_locks_out_new_motion_before_grbl_has_answered(make: Callable[..., MachineController]) -> None:
    ctrl = make()
    transport = ctrl.transport
    assert transport is not None
    transport.send_realtime = lambda cmd: None  # type: ignore[method-assign]
    stopper = threading.Thread(target=ctrl.estop)
    stopper.start()
    _wait(ctrl._estop_event.is_set)
    time.sleep(0.05)
    with pytest.raises(MachineStateError):
        ctrl.jog(5.0, 0.0)
    stopper.join(3.0)
    assert ctrl.machine_state == MachineState.ERROR  # GRBL never confirmed the reset


def _moves_sent(ctrl: MachineController) -> list[str]:
    transport = ctrl.transport
    assert transport is not None
    original = transport.send_line
    moves: list[str] = []
    transport.send_line = lambda line: (  # type: ignore[method-assign]
        moves.append(line) if "X" in line and not line.startswith("$") else None, original(line))[1]
    return moves


def test_estop_succeeds_when_it_cannot_be_recorded(
    make: Callable[..., MachineController], db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctrl = make()
    ctrl.start_job("job", "ly", {0: _bars(80, length=100.0)}, [0])
    _wait(lambda: ctrl.machine_state == MachineState.RUNNING)

    def full_disk(*_args: Any, **_kwargs: Any) -> None:
        raise OSError("database or disk is full")

    monkeypatch.setattr(db, "update_job", full_disk)
    assert ctrl.estop()["machine_state"] == "ESTOPPED"
    assert not ctrl.is_busy_with_job()


@pytest.mark.parametrize("start_stroke", [None, 3], ids=["start", "recover"])
def test_estop_while_a_job_is_being_set_up_ends_that_job(
    make: Callable[..., MachineController], db: Database, monkeypatch: pytest.MonkeyPatch, start_stroke: int | None
) -> None:
    ctrl = make()
    create = db.create_job

    def create_during_estop(**kwargs: Any) -> None:
        ctrl.estop()
        create(**kwargs)

    monkeypatch.setattr(db, "create_job", create_during_estop)
    moves = _moves_sent(ctrl)
    result = ctrl.start_job("job", "ly", {0: _bars(9)}, [0], recover_from_stroke=start_stroke)
    assert result["job_state"] == "ABORTED"
    assert ctrl.machine_state == MachineState.ESTOPPED
    assert not ctrl.is_busy_with_job(), "a dead job would refuse every reconnect and update"
    row = db.get_job("job")
    assert row is not None and row["job_state"] == "ABORTED"
    assert moves == []


def test_estop_while_a_frame_check_is_prepared_wins(
    make: Callable[..., MachineController], monkeypatch: pytest.MonkeyPatch
) -> None:
    ctrl = make()
    compile_frame = controller_motion.compile_frame_gcode
    monkeypatch.setattr(
        controller_motion, "compile_frame_gcode", lambda *a, **k: (ctrl.estop(), compile_frame(*a, **k))[1]
    )
    moves = _moves_sent(ctrl)
    with pytest.raises(MachineStateError):
        ctrl.frame_check([10.0, 10.0, 60.0, 60.0])
    time.sleep(0.2)
    assert ctrl.machine_state == MachineState.ESTOPPED
    assert moves == []


def test_operation_starting_at_the_same_moment_cannot_cancel_the_estop(
    make: Callable[..., MachineController],
) -> None:
    """Starting an operation clears the stop flags; an E-Stop already waiting must raise them again."""
    ctrl = make()
    with ctrl._state_lock:
        stopper = threading.Thread(target=ctrl.estop)
        stopper.start()
        _wait(ctrl._estop_event.is_set)
        ctrl._estop_event.clear()  # as start_job, home and unlock do under this lock
        ctrl._abort_event.clear()
    stopper.join(3.0)
    moves = _moves_sent(ctrl)
    ctrl._send_sync_lines(["G0 X10"])  # the rest of that operation
    assert moves == []


@pytest.mark.parametrize("sender", ["job", "single commands"])
def test_no_line_follows_the_reset_of_an_estop(
    make: Callable[..., MachineController], monkeypatch: pytest.MonkeyPatch, sender: str
) -> None:
    """The E-Stop comes between deciding to send a line and sending it."""
    ctrl = make()
    transport = ctrl.transport
    assert transport is not None
    line, realtime, note = transport.send_line, transport.send_realtime, ctrl._update_pen_state_from_cmd
    sent: list[str] = []
    reset = threading.Event()
    stopper = threading.Thread(target=ctrl.estop)

    def send_realtime(cmd: bytes) -> None:
        if cmd == b"\x18":
            sent.append("reset")
            reset.set()
        realtime(cmd)

    def stop_first(cmd: str) -> None:
        note(cmd)
        if "X" in cmd and stopper.ident is None:
            stopper.start()
            reset.wait(0.3)

    monkeypatch.setattr(transport, "send_line", lambda cmd: (sent.append(cmd), line(cmd))[1])
    monkeypatch.setattr(transport, "send_realtime", send_realtime)
    monkeypatch.setattr(ctrl, "_update_pen_state_from_cmd", stop_first)
    if sender == "job":
        ctrl.start_job("job", "ly", {0: _bars(9)}, [0])
    else:
        ctrl._send_sync_lines(["G0 X10", "G0 X20"])
    _wait(lambda: stopper.ident is not None)
    stopper.join(5.0)
    time.sleep(0.1)
    assert ctrl.machine_state == MachineState.ESTOPPED
    assert [cmd for cmd in sent[sent.index("reset") :] if "X" in cmd and cmd != "$X"] == []


def test_pausing_does_not_hold_back_the_pen_lift_of_an_estop(make: Callable[..., MachineController]) -> None:
    ctrl = make(STEPPER)
    transport = ctrl.transport
    assert transport is not None
    ctrl.estop()
    holds: list[bytes] = []
    transport.send_realtime = lambda cmd: holds.append(cmd) if cmd == b"!" else None  # type: ignore[method-assign]
    ctrl._feed_hold()
    assert holds == []


@pytest.mark.parametrize("action", ["home", "unlock"])
def test_homing_or_unlocking_asked_for_before_the_estop_does_not_follow_it(
    make: Callable[..., MachineController], action: str
) -> None:
    """Both are allowed after an E-Stop, but not when they were only waiting for their turn."""
    ctrl = make()
    waiting = threading.Event()
    seen = ctrl._estop_done.wait
    ctrl._estop_done.wait = lambda timeout=None: (seen(timeout), waiting.set())[0]  # type: ignore[method-assign]
    errors: list[Exception] = []

    def run() -> None:
        try:
            getattr(ctrl, action)()
        except MachineStateError as exc:
            errors.append(exc)

    sent: list[str] = []
    worker = threading.Thread(target=run)
    with ctrl._op_lock:  # another operation is under way
        worker.start()
        assert waiting.wait(5.0)
        time.sleep(0.05)
        ctrl.estop()
        transport = ctrl.transport
        assert transport is not None
        original = transport.send_line
        transport.send_line = lambda line: (sent.append(line), original(line))[1]  # type: ignore[method-assign]
    worker.join(10.0)
    assert errors and ctrl.machine_state == MachineState.ESTOPPED
    assert sent == []
    getattr(ctrl, "unlock")()  # asked for afterwards, it works
    assert ctrl.machine_state == MachineState.IDLE


@pytest.mark.parametrize("draw", ["size_lines", "pen_trial"])
def test_estop_while_a_calibration_drawing_is_prepared_wins(
    make: Callable[..., MachineController], monkeypatch: pytest.MonkeyPatch, draw: str
) -> None:
    ctrl = make()
    ctrl.zero()
    name = f"compile_{draw}"
    compile_lines = getattr(controller_calibration, name)
    monkeypatch.setattr(
        controller_calibration, name, lambda *a, **k: (ctrl.estop(), compile_lines(*a, **k))[1]
    )
    moves = _moves_sent(ctrl)
    with pytest.raises(MachineStateError):
        ctrl.draw_size_lines(100.0, 100.0) if draw == "size_lines" else ctrl.draw_pen_trial()
    time.sleep(0.2)
    assert ctrl.machine_state == MachineState.ESTOPPED
    assert moves == []


def test_estop_during_a_pause_is_not_reset_away(
    make: Callable[..., MachineController], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Pausing resets GRBL to stand still. After an E-Stop that would cut its pen lift short."""
    ctrl = make()
    ctrl.start_job("job", "ly", {0: _bars(9)}, [0])
    _wait(lambda: ctrl.streamer.last_acked_line > 3)
    wait_states = ctrl._wait_grbl_states
    resets: list[bytes] = []

    def stop_first(*args: Any, **kwargs: Any) -> bool:
        ctrl.estop()
        transport = ctrl.transport
        assert transport is not None
        original = transport.send_realtime
        monkeypatch.setattr(
            transport, "send_realtime", lambda c: (resets.append(c) if c == b"\x18" else None, original(c))[1]
        )
        return wait_states(*args, **kwargs)

    monkeypatch.setattr(ctrl, "_wait_grbl_states", stop_first)
    ctrl.pause_job("job")
    assert ctrl.machine_state == MachineState.ESTOPPED
    assert resets == []


@pytest.mark.parametrize("value", [float("nan"), float("inf")])
def test_positions_that_are_not_numbers_are_refused(make: Callable[..., MachineController], value: float) -> None:
    ctrl = make()
    for action in (
        lambda: ctrl.jog(value, 0.0),
        lambda: ctrl.jog(0.0, 1.0, value),
        lambda: ctrl.move_to(1.0, value),
        lambda: ctrl.move_to(1.0, 1.0, feed=value),
    ):
        with pytest.raises(ValueError):
            action()
        assert ctrl.machine_state == MachineState.IDLE


def test_the_two_estop_channels_of_the_workbench_reset_grbl_once(make: Callable[..., MachineController]) -> None:
    """WebSocket and REST both deliver it; a second reset would cut the pen lift short."""
    ctrl = make(STEPPER)
    transport = ctrl.transport
    assert transport is not None
    resets: list[bytes] = []
    original = transport.send_realtime
    transport.send_realtime = lambda cmd: (  # type: ignore[method-assign]
        resets.append(cmd) if cmd == b"\x18" else None, original(cmd))[1]
    threads = [threading.Thread(target=ctrl.estop) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(3.0)
    ctrl.estop()
    assert len(resets) == 1
    time.sleep(0.4)
    ctrl.estop()  # pressed again later: always obeyed
    assert len(resets) == 2


def test_console_cannot_move_an_estopped_machine(make: Callable[..., MachineController]) -> None:
    ctrl = make()
    ctrl.estop()
    for command in ("G0 X10", "$J=G91 X5 F500", "$H"):
        with pytest.raises(MachineStateError):
            ctrl.send_raw_command(command)
    assert any(line.startswith("$0=") for line in ctrl.send_raw_command("$$")["responses"])
    ctrl.send_raw_command("$X")
    assert ctrl.machine_state == MachineState.IDLE
    ctrl.jog(5.0, 0.0)
    _wait(lambda: ctrl.machine_state == MachineState.IDLE)
    assert not ctrl._estop_event.is_set()


@pytest.mark.parametrize("how", ["disconnect", "alarm"])
def test_link_or_alarm_during_the_last_strokes_is_not_a_finished_job(
    make: Callable[..., MachineController], db: Database, how: str
) -> None:
    ctrl = make(speed=1.0)
    ctrl.start_job("job", "ly", {0: _bars(1, length=200.0)}, [0])
    # Everything is acknowledged; GRBL is still drawing what it has queued.
    _wait(lambda: ctrl.streamer.is_drained and ctrl.streamer.last_acked_line > 5)
    transport: Any = ctrl.transport
    transport.inject_disconnect() if how == "disconnect" else transport.inject_alarm(2)
    worker = ctrl._worker_thread
    assert worker is not None
    worker.join(3.0)
    assert not worker.is_alive()
    assert ctrl.job_state == JobState.FAILED
    assert ctrl.machine_state == (MachineState.ERROR if how == "disconnect" else MachineState.ALARM)
    row = db.get_job("job")
    assert row is not None and row["job_state"] == "FAILED"


def test_unlock_works_after_an_alarm_while_acknowledgements_are_outstanding(
    make: Callable[..., MachineController],
) -> None:
    ctrl = make(speed=1.0)
    # Few enough lines to be sent at once, and enough that GRBL has not acknowledged all of them
    ctrl.start_job("job", "ly", {0: _bars(4, length=60.0)}, [0])
    _wait(lambda: ctrl.streamer.sent_count >= len(_bars(4).lines) and not ctrl.streamer.is_drained)
    transport: Any = ctrl.transport
    transport.inject_alarm(2)
    _wait(lambda: ctrl.machine_state == MachineState.ALARM)
    assert ctrl.unlock() == {"machine_state": "IDLE"}


def test_second_page_gets_its_own_periodic_breakpoints(
    make: Callable[..., MachineController], db: Database
) -> None:
    """A power loss on page 2 must not send the pen back to its first stroke."""
    ctrl = make()
    ctrl.start_job("job", "ly", {0: _bars(60), 1: _bars(60)}, [0, 1])
    _wait(lambda: ctrl.machine_state == MachineState.PAPER_CHANGE)
    ctrl.paper_ready("job", 1)

    def on_page_two() -> bool:
        point = db.get_latest_checkpoint("job")
        assert ctrl.machine_state == MachineState.RUNNING, "page finished without a breakpoint"
        return bool(point and point["page_index"] == 1 and 0 < point["stroke_index"] < 60)

    _wait(on_page_two)


@pytest.mark.parametrize("leave", ["abort", "estop_while_paused", "paused"])
def test_alarms_are_reported_again_after_a_stop(make: Callable[..., MachineController], leave: str) -> None:
    ctrl = make()
    ctrl.start_job("job", "ly", {0: _bars(80)}, [0])
    _wait(lambda: ctrl.streamer.last_acked_line > 20)
    if leave == "abort":
        ctrl.abort_job("job")
    else:
        ctrl.pause_job("job")
        if leave == "estop_while_paused":
            ctrl.estop()
            ctrl.unlock()
    transport: Any = ctrl.transport
    transport.inject_alarm(1)
    assert ctrl.machine_state == MachineState.ALARM


def test_aborting_a_finished_job_changes_nothing(make: Callable[..., MachineController], db: Database) -> None:
    ctrl = make(speed=200.0)
    ctrl.start_job("job", "ly", {0: _bars(3)}, [0])
    _wait(lambda: ctrl.job_state == JobState.COMPLETED)
    transport: Any = ctrl.transport
    transport.inject_alarm(1)
    ctrl.abort_job("job")
    assert ctrl.machine_state == MachineState.ALARM
    row = db.get_job("job")
    assert row is not None and row["job_state"] == "COMPLETED"


def _set_z_zero_away_from_machine_zero(ctrl: MachineController) -> None:
    ctrl.jog(0.0, 0.0, dz=-6.0)
    _wait(lambda: ctrl.machine_state == MachineState.IDLE)
    ctrl.send_raw_command("G92 Z0")
    assert ctrl._wco.z == pytest.approx(-6.0, abs=0.01)


def _pen_height(ctrl: MachineController) -> float:
    ctrl._wait_grbl_idle(2.0)
    return float(ctrl.transport._mpos[2])  # type: ignore[union-attr]


@pytest.mark.parametrize("stop", ["pause", "abort", "estop"])
def test_z_zero_survives_the_soft_reset(make: Callable[..., MachineController], stop: str) -> None:
    """GRBL forgets G92 on reset; lifting to the old number would then drive the pen elsewhere."""
    ctrl = make(STEPPER)
    _set_z_zero_away_from_machine_zero(ctrl)
    ctrl.start_job("job", "ly", {0: _bars(80, profile=STEPPER)}, [0])
    _wait(lambda: ctrl.streamer.last_acked_line > 40)
    if stop == "estop":
        ctrl.estop()
        ctrl.unlock()
    else:
        (ctrl.pause_job if stop == "pause" else ctrl.abort_job)("job")
    assert _pen_height(ctrl) == pytest.approx(-6.0, abs=0.05)
    ctrl.set_pen("down")
    assert _pen_height(ctrl) == pytest.approx(-1.5, abs=0.05)


def test_disconnecting_mid_job_stops_and_lifts_first(make: Callable[..., MachineController], db: Database) -> None:
    ctrl = make(STEPPER, speed=2.0)
    with pytest.raises(MachineStateError):
        ctrl.start_job("job", "ly", {0: _bars(80, profile=STEPPER)}, [0])
        ctrl.connect("MOCK", 115200, STEPPER, mock=True)
    _wait(lambda: ctrl.streamer.last_acked_line > 40)
    transport: Any = ctrl.transport
    ctrl.disconnect()
    assert transport._mpos[2] == pytest.approx(0.0, abs=0.05)
    point = db.get_latest_checkpoint("job")
    assert point is not None and point["stroke_index"] > 0


def test_a_dot_the_pen_only_travelled_to_is_still_drawn() -> None:
    c = _page([[10, 10, 12, 10], [20, 10, 20.03, 10], [30, 10, 32, 10]])
    at_dot = c.stroke_start_xy[1]
    stroke, _ = locate_resume_point(c, c.stroke_to_line[2], at_dot, start_line=0, planner_blocks=15)
    assert stroke == 1
