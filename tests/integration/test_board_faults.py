"""Faults of the control board itself: limit alarms that halt GRBL, and reboots in the middle of work."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path
import time
from typing import Any

import pytest

from inkcraft.api.schemas import ComposedPage, JobState, MachineProfile, MachineState, PenConfig, StrokeItem
from inkcraft.core.db import Database
from inkcraft.core.events import EventBus
from inkcraft.gcode.compiler import CompiledGcode, compile_page_gcode
from inkcraft.grbl import controller_io
from inkcraft.grbl.controller import MachineController
from inkcraft.grbl.controller_types import MachineStateError
from inkcraft.grbl.resume import locate_resume_point

SERVO = MachineProfile(profile_id="servo")
STEPPER = MachineProfile(
    profile_id="z",
    pen=PenConfig(mode="z", dwell_ms=0, down_delay_ms=0, up_delay_ms=0, z_up_mm=0.0, z_down_mm=4.5),
    feed_draw=600.0,
)


def _bars(count: int, length: float, profile: MachineProfile = SERVO) -> CompiledGcode:
    strokes = [
        StrokeItem(id=i, kind="text", pts=[10.0 + i * 2.0, 10.0, 10.0 + i * 2.0, 10.0 + length]) for i in range(count)
    ]
    return compile_page_gcode(ComposedPage(page_index=0, width_mm=210.0, height_mm=297.0, strokes=strokes), profile)


def _wait(cond: Callable[[], Any], timeout_s: float = 10.0) -> None:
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

    def build(profile: MachineProfile = SERVO, speed: float = 5.0) -> MachineController:
        ctrl = MachineController(EventBus(), db, mock_speed_multiplier=speed)
        ctrl.connect("MOCK", 115200, profile, mock=True)
        ctrl._expect_reset_until = float("-inf")  # As if connected a while ago
        made.append(ctrl)
        return ctrl

    yield build
    for ctrl in made:
        ctrl.disconnect()


def _progress(ctrl: MachineController) -> int:
    snap = ctrl._snapshot_breakpoint()
    if snap is None:
        return 0
    wpos = snap.wpos["x"], snap.wpos["y"]
    return locate_resume_point(
        snap.compiled, snap.acked_line, wpos, start_line=snap.start_line, planner_blocks=snap.planner_blocks
    )[0]


def _writing(ctrl: MachineController, profile: MachineProfile = SERVO) -> Any:
    ctrl.start_job("job", "ly", {0: _bars(40, 20.0, profile)}, [0])
    # Lines are acknowledged well before they are drawn, so also wait until some strokes are done.
    _wait(lambda: ctrl.streamer.last_acked_line > 25 and _progress(ctrl) > 1, timeout_s=30.0)
    return ctrl.transport


@pytest.mark.parametrize("code", [1, 2])
@pytest.mark.parametrize("leave", ["unlock", "raw $X", "home"])
def test_a_limit_alarm_can_be_left_directly(make: Callable[..., MachineController], code: int, leave: str) -> None:
    """GRBL reads nothing but a soft reset after ALARM:1 and ALARM:2, so a bare `$X` times out."""
    ctrl = make()
    _writing(ctrl).inject_alarm(code)
    assert ctrl.machine_state == MachineState.ALARM
    {"unlock": ctrl.unlock, "home": ctrl.home, "raw $X": lambda: ctrl.send_raw_command("$X")}[leave]()
    assert ctrl.machine_state == MachineState.IDLE
    assert ctrl.job_state == JobState.FAILED
    ctrl.jog(1.0, 0.0)


def test_other_alarms_are_unlocked_without_losing_the_zero_point(make: Callable[..., MachineController]) -> None:
    ctrl = make()
    ctrl.move_to(20.0, 20.0)
    ctrl.zero()
    transport: Any = ctrl.transport
    transport.inject_alarm(9)
    transport._emit("Grbl 1.1h ['$' for help]")  # GRBL greets again after a failed homing cycle
    assert ctrl.get_status_snapshot()["alarm_code"] == 9
    ctrl.unlock()
    assert transport._wco[0] == pytest.approx(20.0, abs=0.01)


def test_a_reboot_ends_the_job_with_a_breakpoint(make: Callable[..., MachineController], db: Database) -> None:
    ctrl = make()
    _writing(ctrl).inject_restart()
    assert ctrl.machine_state == MachineState.ALARM
    assert ctrl.job_state == JobState.FAILED
    assert ctrl.get_status_snapshot()["work_zero"] == "unknown"
    worker = ctrl._worker_thread
    assert worker is not None
    worker.join(2.0)
    assert not worker.is_alive()
    point = db.get_latest_checkpoint("job")
    assert point is not None and 0 < point["stroke_index"] < 40
    assert ctrl.unlock() == {"machine_state": "IDLE"}


@pytest.mark.parametrize("state", ["paused", "idle"])
def test_a_reboot_between_strokes_is_noticed_too(make: Callable[..., MachineController], state: str) -> None:
    """Resuming afterwards would write at the wrong place, as the zero point is gone."""
    ctrl = make()
    transport: Any = ctrl.transport
    if state == "paused":
        _writing(ctrl)
        ctrl.pause_job("job")
        ctrl._expect_reset_until = float("-inf")
    transport.inject_restart()
    assert ctrl.machine_state == MachineState.ALARM
    if state == "paused":
        assert ctrl.job_state == JobState.FAILED


def test_the_pen_is_lifted_off_the_paper_after_a_reboot(make: Callable[..., MachineController]) -> None:
    """GRBL restarts at Z0 with the pen still down; moving to "Z0 = up" would not lift it."""
    ctrl = make(STEPPER)
    transport = _writing(ctrl, STEPPER)
    _wait(lambda: ctrl._pen_state == "down" and abs(ctrl._wpos.z - 4.5) < 1e-3)
    transport.inject_restart()
    ctrl.unlock()
    ctrl._wait_grbl_idle(2.0)
    assert transport._mpos[2] == pytest.approx(-4.5, abs=0.01)
    assert ctrl._wpos.z == pytest.approx(0.0, abs=0.01)


@pytest.mark.parametrize("cause", ["pause", "estop", "$RST=$"])
def test_a_reset_we_asked_for_is_not_a_reboot(make: Callable[..., MachineController], cause: str) -> None:
    ctrl = make()
    transport: Any = ctrl.transport
    if cause == "pause":
        _writing(ctrl)
        ctrl.pause_job("job")
        assert ctrl.machine_state == MachineState.PAUSED
    elif cause == "estop":
        ctrl.estop()
        assert ctrl.machine_state == MachineState.ESTOPPED
    else:
        ctrl.send_raw_command(cause)
        transport._emit("Grbl 1.1h ['$' for help]")
        assert ctrl.machine_state == MachineState.IDLE


def test_a_reboot_without_a_greeting_does_not_hang_the_job(
    make: Callable[..., MachineController], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(controller_io, "_SILENCE_TIMEOUT_S", 0.5)
    ctrl = make()
    transport = _writing(ctrl)
    transport.send_line = lambda line: None  # Everything sent from now on is lost
    transport.inject_restart(banner=False)
    _wait(lambda: ctrl.job_state == JobState.FAILED, 5.0)
    assert ctrl.machine_state == MachineState.ALARM


def test_only_the_pen_height_can_be_zeroed_while_changing_the_pen(make: Callable[..., MachineController]) -> None:
    """Moving X/Y zero half-way through a page would shift everything still to be written."""
    ctrl = make(STEPPER)
    transport = _writing(ctrl, STEPPER)
    ctrl.enter_pen_change("job")
    before = list(transport._wco)
    for attempt in (
        ctrl.zero,
        lambda: ctrl.zero(["X", "Z"]),
        lambda: ctrl.send_raw_command("G92 X0 Y0"),
        lambda: ctrl.send_raw_command("G92.1"),
        lambda: ctrl.send_raw_command("G10 L20 P1 X0"),
        lambda: ctrl.send_raw_command("G55"),
        lambda: ctrl.send_raw_command("$100=90"),
        lambda: ctrl.send_raw_command("G90 G92 Z0 Y0"),
    ):
        with pytest.raises(MachineStateError, match="X/Y 零点"):
            attempt()
    assert transport._wco == before

    ctrl.jog(0.0, 0.0, dz=1.5)  # The new pen sits higher
    ctrl._wait_grbl_idle(2.0)
    ctrl.zero(["Z"])
    assert transport._wco[:2] == before[:2]
    assert transport._wco[2] == pytest.approx(before[2] + 1.5, abs=0.01)
    ctrl.send_raw_command("G92 Z0")
    assert ctrl.resume_job("job")["job_state"] == "STREAMING"


def test_an_announced_reset_still_loses_the_zero_point(make: Callable[..., MachineController]) -> None:
    """`$C` makes GRBL reset itself: no fault, but the G92 offset is gone all the same."""
    ctrl = make()
    ctrl.zero()
    assert ctrl.get_status_snapshot()["work_zero"] == "set"
    ctrl._expect_reset_until = float("inf")
    ctrl.transport._emit("Grbl 1.1h ['$' for help]")  # type: ignore[union-attr]
    assert ctrl.machine_state == MachineState.IDLE
    assert ctrl.get_status_snapshot()["work_zero"] == "unknown"
