"""When the operator is called for: paper, pen, finished job, fault. Each occurrence has one id."""

from __future__ import annotations

from collections.abc import Callable, Iterator
import time
from typing import Any

import pytest

from inkcraft.api.schemas import ComposedPage, JobState, MachineProfile, MachineState, StrokeItem
from inkcraft.core.events import EventBus
from inkcraft.gcode.compiler import CompiledGcode, compile_page_gcode
from inkcraft.grbl.controller import MachineController

PROFILE = MachineProfile(profile_id="servo")


PENS = [
    {"index": 0, "pen_id": "k", "name": "黑色", "color": "#1A1A1A"},
    {"index": 1, "pen_id": "r", "name": "红色", "color": "#C62828"},
]


def _bars(count: int = 3, length: float = 1.0, pens: tuple[int, ...] = (0,)) -> CompiledGcode:
    """``count`` strokes with each of ``pens``, one pen after the other."""
    strokes = [
        StrokeItem(id=i, kind="text", pts=[10.0 + i * 2, 10.0, 10.0 + i * 2, 10.0 + length], pen=pens[i // count])
        for i in range(count * len(pens))
    ]
    return compile_page_gcode(ComposedPage(page_index=0, width_mm=210, height_mm=297, strokes=strokes), PROFILE)


def _wait(cond: Callable[[], Any], timeout_s: float = 15.0) -> None:
    deadline = time.monotonic() + timeout_s
    while not cond():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.005)


@pytest.fixture
def ctrl() -> Iterator[MachineController]:
    controller = MachineController(EventBus(), None, mock_speed_multiplier=50.0)
    controller.connect("MOCK", 115200, PROFILE, mock=True)
    yield controller
    controller.disconnect()


@pytest.fixture
def seen(ctrl: MachineController) -> list[tuple[str, str]]:
    """Every distinct (kind, id) broadcast, in order."""
    out: list[tuple[str, str]] = []

    def listen(env: dict[str, Any]) -> None:
        att = env["data"].get("attention") if env["type"] == "machine.status" else None
        if att and (att["kind"], att["id"]) not in out:
            out.append((att["kind"], att["id"]))

    ctrl._bus.add_sync_listener(listen)
    return out


def _attention(ctrl: MachineController) -> dict[str, Any] | None:
    return ctrl.get_status_snapshot()["attention"]


def _kinds(seen: list[tuple[str, str]]) -> list[str]:
    return [kind for kind, _ in seen]


def test_each_sheet_and_the_end_call_once(ctrl: MachineController, seen: list[tuple[str, str]]) -> None:
    ctrl.start_job("job", "ly", {i: _bars() for i in range(3)}, [0, 1, 2])
    for page in (1, 2):
        _wait(lambda: ctrl.machine_state == MachineState.PAPER_CHANGE)
        att = _attention(ctrl)
        assert att is not None and att["kind"] == "paper"
        assert f"第 {page} 页" in att["message"] and f"第 {page + 1} 页" in att["message"]
        ctrl.paper_ready("job", page)
        assert (_attention(ctrl) or {}).get("id") != att["id"]
    _wait(lambda: ctrl.job_state == JobState.COMPLETED)
    _wait(lambda: len(seen) == 3)
    assert _kinds(seen) == ["paper", "paper", "done"]
    # A page opened later gets the same id, by which it can tell that it has reminded already.
    assert (_attention(ctrl) or {})["id"] == seen[-1][1]
    ctrl.start_job("next", "ly", {0: _bars(40, 20.0)}, [0])
    assert _attention(ctrl) is None


def test_frame_check_while_waiting_for_paper_is_the_same_call(ctrl: MachineController) -> None:
    ctrl.start_job("job", "ly", {0: _bars(), 1: _bars()}, [0, 1])
    _wait(lambda: ctrl.machine_state == MachineState.PAPER_CHANGE)
    before = _attention(ctrl)
    ctrl.frame_check([10.0, 10.0, 60.0, 60.0])
    during = _attention(ctrl)
    assert before and during and before["id"] == during["id"]
    _wait(lambda: ctrl.machine_state == MachineState.PAPER_CHANGE)
    assert (_attention(ctrl) or {})["id"] == before["id"]


@pytest.mark.parametrize("stop", ["abort", "estop"])
@pytest.mark.parametrize("when", ["writing", "waiting"])
def test_stopping_on_purpose_calls_nobody(
    ctrl: MachineController, seen: list[tuple[str, str]], stop: str, when: str
) -> None:
    pages = {0: _bars(60, 30.0) if when == "writing" else _bars(), 1: _bars()}
    ctrl.start_job("job", "ly", pages, [0, 1])
    if when == "writing":
        _wait(lambda: ctrl.streamer.last_acked_line > 10)
    else:
        _wait(lambda: _kinds(seen) == ["paper"])
    ctrl.abort_job("job") if stop == "abort" else ctrl.estop()
    assert _attention(ctrl) is None
    time.sleep(0.3)
    assert _attention(ctrl) is None
    if stop == "estop":
        ctrl.unlock()
        assert _attention(ctrl) is None
    assert _kinds(seen) == ([] if when == "writing" else ["paper"])


@pytest.mark.parametrize("fault", ["alarm", "error", "disconnect", "restart"])
def test_a_fault_calls_once_and_never_reports_done(
    ctrl: MachineController, seen: list[tuple[str, str]], fault: str
) -> None:
    ctrl.start_job("job", "ly", {0: _bars(60, 30.0)}, [0])
    _wait(lambda: ctrl.streamer.last_acked_line > 10)
    transport: Any = ctrl.transport
    ctrl._expect_reset_until = float("-inf")  # The greeting that answered connecting is long past.
    getattr(transport, f"inject_{fault}")()
    _wait(lambda: ctrl.machine_state in (MachineState.ALARM, MachineState.ERROR))
    _wait(lambda: ctrl.job_state == JobState.FAILED)
    time.sleep(0.3)  # Status reports and the worker describe the same fault again.
    assert _kinds(seen) == ["fault"]


def test_the_next_alarm_is_a_new_call(ctrl: MachineController, seen: list[tuple[str, str]]) -> None:
    transport: Any = ctrl.transport
    transport.inject_alarm(1)
    transport.inject_alarm(1)
    assert _attention(ctrl) is not None
    ctrl.unlock()
    assert _attention(ctrl) is None
    transport.inject_alarm(1)
    assert _kinds(seen) == ["fault", "fault"]


def test_pen_change_calls_until_resumed(ctrl: MachineController) -> None:
    ctrl.start_job("job", "ly", {0: _bars(60, 30.0)}, [0])
    _wait(lambda: ctrl.streamer.last_acked_line > 10)
    ctrl.enter_pen_change("job")
    assert (_attention(ctrl) or {})["kind"] == "pen"
    ctrl.resume_job("job")
    assert _attention(ctrl) is None


def test_an_automatic_pen_change_names_the_pen_and_calls_once(
    ctrl: MachineController, seen: list[tuple[str, str]]
) -> None:
    ctrl.start_job("job", "ly", {0: _bars(pens=(0, 1))}, [0], pens=PENS)
    _wait(lambda: ctrl.machine_state == MachineState.PEN_CHANGE)
    att = _attention(ctrl)
    assert att is not None and (att["kind"], att["message"]) == ("pen", "请换上「红色」笔")
    _wait(lambda: _kinds(seen) == ["pen"])
    ctrl.resume_job("job")
    assert (_attention(ctrl) or {}).get("id") != att["id"]
    _wait(lambda: _kinds(seen) == ["pen", "done"])


def test_paper_and_pen_due_together_are_one_call(ctrl: MachineController, seen: list[tuple[str, str]]) -> None:
    ctrl.start_job("job", "ly", {0: _bars(pens=(0,)), 1: _bars(pens=(1,))}, [0, 1], pens=PENS)
    _wait(lambda: ctrl.machine_state == MachineState.PAPER_CHANGE)
    att = _attention(ctrl)
    assert att is not None and att["kind"] == "paper"
    assert att["message"] == "第 1 页已写完，请换上第 2 页的纸，并换上「红色」笔"
    _wait(lambda: _kinds(seen) == ["paper"])
    ctrl.paper_ready("job", 1)
    _wait(lambda: _kinds(seen) == ["paper", "done"])


def test_turning_the_stack_is_one_call_of_its_own(ctrl: MachineController, seen: list[tuple[str, str]]) -> None:
    pages = {i: _bars(pens=(1 if i == 1 else 0,)) for i in range(5)}
    ctrl.start_job("job", "ly", pages, [0, 2, 4, 1, 3], pens=PENS, duplex=True)
    messages = []
    for page in (2, 4, 1, 3):
        _wait(lambda: ctrl.machine_state == MachineState.PAPER_CHANGE)
        att = _attention(ctrl)
        assert att is not None
        messages.append(att["message"])
        ctrl.paper_ready("job", page)
    assert messages == [
        "第 1 页已写完，请换上第 3 页的纸",
        "第 3 页已写完，请换上第 5 页的纸",
        "正面已全部写完，请把整叠纸左右翻面，并换上「红色」笔；背面从第 2 页开始写",
        "第 2 页（背面）已写完，请放上第 3 页那张纸，空白面朝上，并换上「黑色」笔",
    ]
    _wait(lambda: _kinds(seen) == ["paper", "paper", "flip", "paper", "done"])


@pytest.mark.parametrize("stop", ["abort", "estop"])
@pytest.mark.parametrize("when", ["waiting to turn", "writing the back"])
def test_stopping_around_the_turn_and_going_on_does_not_call_again(
    ctrl: MachineController, seen: list[tuple[str, str]], stop: str, when: str
) -> None:
    pages = {0: _bars(), 1: _bars(60, 30.0), 2: _bars(), 3: _bars()}
    order = [0, 2, 1, 3]
    ctrl.start_job("job", "ly", pages, order, duplex=True)
    _wait(lambda: ctrl.machine_state == MachineState.PAPER_CHANGE)
    ctrl.paper_ready("job", 2)
    _wait(lambda: _kinds(seen) == ["paper", "flip"])
    if when == "writing the back":
        ctrl.paper_ready("job", 1)
        _wait(lambda: ctrl.streamer.last_acked_line > 10)
    ctrl.abort_job("job") if stop == "abort" else ctrl.estop()
    time.sleep(0.3)
    assert _attention(ctrl) is None
    if stop == "estop":
        ctrl.unlock()
    _wait(lambda: ctrl.machine_state == MachineState.IDLE)
    ctrl.zero()
    # Going on starts with the back at once: its sheet was asked for by the recovery card.
    ctrl.start_job("again", "ly", {i: pages[i] for i in (1, 3)}, [1, 3], 1, recover_from_stroke=0, duplex=True)
    assert _attention(ctrl) is None
    _wait(lambda: _kinds(seen) == ["paper", "flip", "paper"], 40.0)
    ctrl.paper_ready("again", 3)
    _wait(lambda: _kinds(seen) == ["paper", "flip", "paper", "done"])


def test_estop_at_an_automatic_pen_change_ends_the_call(ctrl: MachineController) -> None:
    ctrl.start_job("job", "ly", {0: _bars(pens=(0, 1))}, [0], pens=PENS)
    _wait(lambda: ctrl.machine_state == MachineState.PEN_CHANGE)
    ctrl.estop()
    time.sleep(0.3)
    assert _attention(ctrl) is None and ctrl.machine_state == MachineState.ESTOPPED


def test_a_restart_of_the_board_while_waiting_for_paper_is_a_new_call(
    ctrl: MachineController, seen: list[tuple[str, str]]
) -> None:
    ctrl.start_job("job", "ly", {0: _bars(), 1: _bars()}, [0, 1])
    _wait(lambda: _kinds(seen) == ["paper"])
    ctrl._expect_reset_until = float("-inf")
    transport: Any = ctrl.transport
    transport.inject_restart()
    _wait(lambda: _kinds(seen) == ["paper", "fault"])
    assert "重启" in (_attention(ctrl) or {})["message"]
    time.sleep(0.3)
    assert _kinds(seen) == ["paper", "fault"]
    ctrl.unlock()
    assert _attention(ctrl) is None


def test_a_failed_calibration_drawing_says_what_failed(ctrl: MachineController) -> None:
    ctrl.zero()
    ctrl.draw_size_lines(100.0, 100.0)
    transport: Any = ctrl.transport
    transport.inject_error()
    _wait(lambda: ctrl.machine_state == MachineState.ALARM)
    att = _attention(ctrl)
    assert att is not None and att["kind"] == "fault" and att["message"].startswith("画尺寸校准线出错")
