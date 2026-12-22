"""Pausing must never skip strokes GRBL acknowledged but had not yet executed."""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from inkcraft.api.schemas import ComposedPage, MachineProfile, MachineState, PenConfig, StrokeItem
from inkcraft.core.db import Database
from inkcraft.core.events import EventBus
from inkcraft.gcode.compiler import CompiledGcode, compile_page_gcode
from inkcraft.grbl.controller import MachineController
from inkcraft.grbl.resume import locate_resume_point

# Same pen timing as the shipped stepper-Z profile: no dwell, so nothing drains the planner.
Z_PEN = PenConfig(mode="z", dwell_ms=0, down_delay_ms=0, up_delay_ms=0, z_up_mm=0.0, z_down_mm=4.5)


def _compile(strokes: list[list[float]]) -> CompiledGcode:
    page = ComposedPage(
        page_index=0,
        width_mm=210.0,
        height_mm=297.0,
        strokes=[StrokeItem(id=i, kind="text", pts=pts) for i, pts in enumerate(strokes)],
    )
    return compile_page_gcode(page, MachineProfile(pen=Z_PEN))


def _bars(count: int) -> CompiledGcode:
    return _compile([[10.0 + i * 2.0, 10.0, 10.0 + i * 2.0, 11.0] for i in range(count)])


def _locate(compiled: CompiledGcode, acked: int, xy: tuple[float, float], start_line: int = 0):
    return locate_resume_point(compiled, acked, xy, start_line=start_line, planner_blocks=15)


def _end_y(compiled: CompiledGcode, stroke: int) -> float:
    """Machine Y of the end of a bar (sign depends on the profile's Y axis)."""
    return compiled.stroke_start_xy[stroke][1] + 1.0


def test_pause_resumes_at_the_stroke_being_drawn_not_the_acked_one() -> None:
    c = _bars(20)
    acked = c.stroke_to_line[8]
    x, y = c.stroke_start_xy[5]
    assert _locate(c, acked, (x, (y + _end_y(c, 5)) / 2)) == (5, c.stroke_to_line[5])
    # Travelling towards stroke 6: stroke 6 is next.
    assert _locate(c, acked, (x + 1.0, (_end_y(c, 5) + c.stroke_start_xy[6][1]) / 2))[0] == 6


def test_finished_stroke_is_not_inked_twice() -> None:
    c = _bars(20)
    x, _ = c.stroke_start_xy[5]
    assert _locate(c, c.stroke_to_line[8], (x, _end_y(c, 5)))[0] == 6


def test_closed_stroke_is_redrawn_when_start_and_end_are_ambiguous() -> None:
    square = [30.0, 30.0, 34.0, 30.0, 34.0, 34.0, 30.0, 34.0, 30.0, 30.0]
    c = _compile([[10.0, 10.0, 12.0, 10.0], square, [50.0, 50.0, 52.0, 50.0]])
    assert _locate(c, c.stroke_to_line[2], c.stroke_start_xy[1])[0] == 1


def test_pause_never_rewinds_before_the_line_this_stream_started_from() -> None:
    c = _bars(20)
    start = c.stroke_to_line[7]
    assert _locate(c, -1, c.stroke_start_xy[7], start) == (7, start)
    assert _locate(c, c.stroke_to_line[8], c.stroke_start_xy[7], start)[0] == 7


def test_pause_after_last_stroke_resumes_at_the_epilogue() -> None:
    c = _bars(3)
    x, _ = c.stroke_start_xy[2]
    stroke, line = _locate(c, len(c.lines) - 1, (x, _end_y(c, 2)))
    assert stroke == 3
    assert line == max(i for i, s in enumerate(c.line_to_stroke) if s == 2) + 1


def test_unmatched_position_falls_back_to_the_oldest_possible_stroke() -> None:
    c = _bars(20)
    stroke, _ = _locate(c, c.stroke_to_line[8], (150.0, 150.0))
    assert stroke <= 5


@pytest.mark.parametrize("delay_s", [0.25, 0.4, 0.6])
def test_controller_pause_does_not_lose_planner_buffered_strokes(tmp_path: Path, delay_s: float) -> None:
    db = Database(tmp_path / "app.db")
    ctrl = MachineController(EventBus(), db, mock_speed_multiplier=1.0)
    ctrl.connect("MOCK", 115200, MachineProfile(profile_id="z", pen=Z_PEN, feed_draw=600.0), mock=True)
    try:
        compiled = _bars(40)
        ctrl.start_job("job_p", "ly_p", {0: compiled}, [0])
        time.sleep(delay_s)
        ctrl.pause_job("job_p")
        job = ctrl._job
        assert job is not None and ctrl.machine_state == MachineState.PAUSED
        reached = sum(1 for x, _ in compiled.stroke_start_xy.values() if x <= job.saved_wpos["x"] + 0.02)
        # Strokes [0, reached-1) are done; the last reached one may be partial or just finished.
        assert max(0, reached - 1) <= job.resume_stroke_idx <= reached
        assert job.resume_line_idx == compiled.stroke_to_line[job.resume_stroke_idx]
    finally:
        ctrl.disconnect()
        db.close()
