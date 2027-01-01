"""Relative mode left behind by a macro, the console or custom G-code must not misplace the pen."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any

import pytest

from inkcraft.api.schemas import ComposedPage, MachineMacro, MachineProfile, PenConfig, StrokeItem
from inkcraft.core.events import EventBus
from inkcraft.gcode.compiler import compile_page_gcode
from inkcraft.grbl.controller import MachineController

PEN = PenConfig(mode="z", dwell_ms=0, down_delay_ms=0, up_delay_ms=0, z_up_mm=5.0, z_down_mm=1.0)
STEPPER = MachineProfile(
    profile_id="z", pen=PEN, macros=[MachineMacro(name="挪一点", gcode="G91; G0 X1")]
)


@pytest.fixture
def ctrl() -> Iterator[MachineController]:
    machine = MachineController(EventBus(), None, mock_speed_multiplier=200.0)
    machine.connect("MOCK", 115200, STEPPER, mock=True)
    machine.zero()
    yield machine
    machine.disconnect()


def _pos(ctrl: MachineController) -> tuple[float, float, float]:
    ctrl._query_status_sync(timeout=1.0)
    return round(ctrl._wpos.x, 2), round(ctrl._wpos.y, 2), round(ctrl._wpos.z, 2)


@pytest.mark.parametrize(
    ("action", "expected"),
    [
        (lambda c: c.set_pen("up"), (0, 0, 5)),
        (lambda c: c.set_pen("down"), (0, 0, 1)),
        (lambda c: c.set_pen("down", override_z_mm=2.0), (0, 0, 2)),
        (lambda c: c.move_to(20.0, 30.0), (20, 30, 5)),
        (lambda c: c.zero(), (0, 0, 5)),
        (lambda c: c.unlock(), (0, 0, 5)),
    ],
    ids=["up", "down", "trial height", "move", "zero", "unlock"],
)
def test_console_left_relative_mode(
    ctrl: MachineController, action: Callable[[MachineController], Any], expected: tuple[float, ...]
) -> None:
    ctrl.send_raw_command("G91")
    if action(ctrl) is not None:
        assert _pos(ctrl) == expected


def test_macro_does_not_leave_relative_mode(ctrl: MachineController) -> None:
    ctrl.run_macro(0)
    ctrl.run_macro(0)
    assert _pos(ctrl) == (2, 0, 5)
    ctrl.send_raw_command("G0 X10")
    assert _pos(ctrl) == (10, 0, 5)


def test_custom_gcode_cannot_make_the_page_relative() -> None:
    profile = STEPPER.model_copy(update={"start_gcode": "G91; G0 Z1", "end_gcode": "G20"})
    page = ComposedPage(
        page_index=0, width_mm=210, height_mm=297, strokes=[StrokeItem(id=0, kind="text", pts=[10, 10, 20, 10])]
    )
    compiled = compile_page_gcode(page, profile)
    lines = compiled.lines
    start, end = lines.index("G91"), lines.index("G20")
    assert lines[start : start + 4] == ["G91", "G0 Z1", "G21", "G90"]
    assert lines[end + 1 : end + 3] == ["G21", "G90"]
    assert compiled.stroke_to_line[0] >= start + 4
