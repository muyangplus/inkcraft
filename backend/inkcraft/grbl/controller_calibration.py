"""Work-zero tracking, calibration drawings and firmware step correction for MachineController."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
import logging
import re
import threading
from typing import Any, Literal

from inkcraft.api.schemas import BrushConfig
from inkcraft.gcode.brush import limited_brush
from inkcraft.gcode.calibration import (
    compile_brush_trial,
    compile_nib_cross,
    compile_nib_scales,
    compile_pen_trial,
    compile_size_lines,
)
from inkcraft.gcode.pens import nib_shifts
from inkcraft.grbl.controller_types import MachineProfile, MachineState, MachineStateError
from inkcraft.machine.calibration import STEP_KEYS, PenTrialPlan, plan_pen_trial
from inkcraft.machine.grbl_settings import parse_setting_line

logger = logging.getLogger(__name__)

# "unknown": not set since connecting, or lost to a reset. "stale": the step setting changed, so the
# stored zero now names another place.
WorkZero = Literal["unknown", "set", "stale"]
FramingKind = Literal["frame", "size_lines", "pen_trial", "nib_offsets", "brush_trial"]
_FRAMING_LABEL: dict[FramingKind, str] = {
    "frame": "外框试跑",
    "size_lines": "画尺寸校准线",
    "pen_trial": "画落笔试写格",
    "nib_offsets": "画笔尖偏移刻度",
    "brush_trial": "试写笔锋",
}
BRUSH_STRENGTHS = (0.5, 1.0, 1.5)

_XY_WORD_RE = re.compile(r"[XY][-+.\d]")
# Commands that move or switch the work coordinate system (G92.1, G10 L2/L20, G54..G59).
_OFFSET_RE = re.compile(r"G0*(?:92\.\d|10|5[4-9])(?!\d)")
_G92_RE = re.compile(r"G0*92(?![.\d])")


def zero_effect(command: str) -> WorkZero | None:
    """What an operator's G-code line does to the XY work zero (None: nothing)."""
    cmd = re.sub(r"\s+", "", command.upper())
    if _G92_RE.search(cmd):
        if not _XY_WORD_RE.search(cmd):
            return None  # Z only
        return "set" if "X" in cmd and "Y" in cmd else "unknown"
    if _OFFSET_RE.search(cmd) or cmd.startswith(("$H", "$RST")):
        return "unknown"
    return None


def changes_coordinates(command: str) -> bool:
    """Whether a line moves the XY work zero or changes what a millimetre is."""
    setting = parse_setting_line(command)
    return (setting is not None and setting[0] in STEP_KEYS) or zero_effect(command) is not None


@dataclass(frozen=True)
class SizeDrawing:
    """The lines on the paper: how long they should be, and the steps they were drawn with."""

    horizontal_mm: float
    vertical_mm: float
    steps: dict[int, float]


@dataclass(frozen=True)
class PenDrawing:
    profile_id: str
    plan: PenTrialPlan


@dataclass(frozen=True)
class NibDrawing:
    """Scales on the paper. Only usable from the work zero they were drawn with."""

    profile_id: str
    pen_ids: tuple[str, ...]  # the first one drew the scales
    crossed: frozenset[str] = frozenset()  # pens that have drawn their cross
    checked: frozenset[str] = frozenset()  # ... and the one that checks the compensation


@dataclass(frozen=True)
class BrushDrawing:
    profile_id: str
    levels: tuple[BrushConfig, ...]  # weakest first


class _ControllerCalibrationMixin:
    """Lines and grids that are drawn to be measured, outside the job workflow."""

    # ------------------------------------------------------------------
    # Work zero
    # ------------------------------------------------------------------

    def _set_work_zero(self, state: WorkZero, reason: str) -> None:
        """Record that the XY work zero was set, lost or invalidated.

        Every one of these also ends the alignment, which was measured from the previous zero.
        """
        self._invalidate_alignment(reason)
        with self._state_lock:
            self._zero_pen_id = None
            self._nib_drawing = None
            if state == "unknown" and self._work_zero == "stale":
                return  # Still needs a new zero, and for the more serious reason.
            self._work_zero = state

    def _note_operator_command(self, command: str, *, accepted: bool = True) -> None:
        """Keep track of what console commands and macros do behind the controller's back."""
        setting = parse_setting_line(command)
        if setting is not None and accepted:
            key, value = setting
            with self._state_lock:
                changed = self._grbl_settings.get(key) != value
                if self._grbl_settings:
                    self._grbl_settings[key] = value
            if key in STEP_KEYS and changed:
                self._steps_changed()
            return
        effect = zero_effect(command)
        if effect == "set" and not accepted:
            effect = "unknown"  # It may have been carried out all the same.
        if effect is not None:
            self._set_work_zero(effect, "设置了新的 0 点" if effect == "set" else "执行了改变坐标系的指令")

    def zero_pen_id(self, first_pen_id: str | None, *, auto_zero: bool = False) -> str | None:
        """Pen the present work zero (or alignment) belongs to: nib offsets count from there.

        Nobody is asked which pen it was. The workbench has the operator put in the first pen of a
        job and set the zero with it; a zero that has served a job before keeps the pen it had then.
        """
        with self._state_lock:
            return first_pen_id if auto_zero or self._zero_pen_id is None else self._zero_pen_id

    def _steps_changed(self) -> None:
        self._set_work_zero("stale", "固件步数已改变")

    def _require_fresh_zero(self) -> None:
        with self._state_lock:
            if self._work_zero == "stale":
                raise MachineStateError("固件步数改变后，原来的 0 点已不准确；请重新把笔尖移到纸角并「设为 0 点」")

    # ------------------------------------------------------------------
    # Motion that is neither a job nor a single move
    # ------------------------------------------------------------------

    def _launch_framing(
        self,
        lines: list[str],
        kind: FramingKind,
        allowed: tuple[MachineState, ...],
        on_done: Callable[[], None] | None = None,
    ) -> None:
        """Stream ``lines`` on the worker thread. The caller holds ``_op_lock``."""
        with self._state_lock:
            # An E-Stop does not take _op_lock, so it may have arrived while compiling. It marks
            # itself as running before it raises the event; never clear the event under its feet.
            stopped = self._estop_event.is_set()
            self._estop_event.clear()
            if not self._estop_done.is_set() or self._machine_state not in allowed:
                if stopped or not self._estop_done.is_set():
                    self._estop_event.set()
                raise MachineStateError(f"当前状态不能开始画线或试跑（{self._machine_state.value}）")
            if self._worker_thread is not None and self._worker_thread.is_alive():
                raise MachineStateError("Previous motion worker is still active")
            self._framing_return_state = self._machine_state
            self._framing_kind = kind
            self._machine_state = MachineState.FRAMING
            self._pen_state = "up"
            self._abort_event.clear()
        self._publish_status()
        self._worker_thread = threading.Thread(
            target=self._run_frame_worker, args=(lines, on_done), name="grbl-frame-worker", daemon=True
        )
        self._worker_thread.start()

    def _run_frame_worker(self, lines: list[str], on_done: Callable[[], None] | None = None) -> None:
        try:
            self._stream_lines(lines, is_job=False)
            if self._wait_motion_done(is_job=False):
                with self._state_lock:
                    if (
                        self._machine_state == MachineState.FRAMING
                        and not self._estop_event.is_set()
                        and not self._abort_event.is_set()
                    ):
                        if on_done is not None:
                            on_done()
                        self._machine_state = self._framing_return_state
                self._publish_status()
        except Exception as exc:
            logger.exception("Frame worker failed: %s", exc)
            with self._state_lock:
                if self._machine_state == MachineState.FRAMING and not self._estop_event.is_set():
                    self._raise_attention("fault", f"{_FRAMING_LABEL[self._framing_kind]}出错：{exc}")
                    self._machine_state = MachineState.ALARM
            self._publish_status()

    def _require_calibration_ready(self) -> MachineProfile:
        with self._state_lock:
            if self._machine_state != MachineState.IDLE:
                raise MachineStateError(f"画校准图案需要写字机空闲（当前 {self._machine_state.value}）")
            if self._work_zero == "stale":
                self._require_fresh_zero()
            if self._work_zero != "set":
                raise MachineStateError("请先把笔尖移到纸角并「设为 0 点」")
            return self._profile

    def draw_size_lines(self, horizontal_mm: float, vertical_mm: float) -> dict[str, Any]:
        with self._op_lock:
            prof = self._require_calibration_ready()
            lines = compile_size_lines(prof, horizontal_mm, vertical_mm)
            with self._state_lock:
                steps = {k: self._grbl_settings[k] for k in STEP_KEYS if k in self._grbl_settings}
            drawing = SizeDrawing(horizontal_mm, vertical_mm, steps)
            self._size_drawing = None

            def done() -> None:
                self._size_drawing = drawing

            self._launch_framing(lines, "size_lines", (MachineState.IDLE,), done)
            return {"machine_state": MachineState.FRAMING.value}

    def draw_pen_trial(self, level_step: float | None = None) -> dict[str, Any]:
        with self._op_lock:
            prof = self._require_calibration_ready()
            plan = plan_pen_trial(prof, self.grbl_settings, level_step)
            lines = compile_pen_trial(prof, plan)
            self._pen_drawing = None

            def done() -> None:
                self._pen_drawing = PenDrawing(prof.profile_id, plan)

            self._launch_framing(lines, "pen_trial", (MachineState.IDLE,), done)
            return {"machine_state": MachineState.FRAMING.value}

    def draw_nib_scales(self, pen_ids: list[str]) -> dict[str, Any]:
        """The first of ``pen_ids`` is in the holder and draws a scale for each of the others."""
        if len(set(pen_ids)) != len(pen_ids):
            raise ValueError("同一支笔不能出现两次")
        with self._op_lock:
            prof = self._require_calibration_ready()
            lines = compile_nib_scales(prof, len(pen_ids))
            drawing = NibDrawing(prof.profile_id, tuple(pen_ids))
            self._nib_drawing = None
            return self._draw_nib(lines, drawing)

    def draw_nib_cross(self, pen_id: str, *, check: bool = False) -> dict[str, Any]:
        """``pen_id`` has been put in: draw its cross onto its scale, compensated for ``check``."""
        with self._op_lock:
            prof = self._require_calibration_ready()
            drawing = self.nib_drawing
            if drawing is None:
                raise MachineStateError("没有可用的刻度：请先装上第一支笔画刻度，之后不要重新设 0 点")
            if pen_id not in drawing.pen_ids[1:]:
                raise ValueError("这支笔没有对应的刻度，请重新画刻度")
            column = drawing.pen_ids.index(pen_id) - 1
            shift = None
            if check:
                pens = [{"index": 0, "pen_id": pen_id}]
                shift = nib_shifts(prof, pens, drawing.pen_ids[0]).get(0, (0.0, 0.0))
            lines = compile_nib_cross(prof, len(drawing.pen_ids), column, shift)
            done = "checked" if check else "crossed"
            return self._draw_nib(lines, replace(drawing, **{done: getattr(drawing, done) | {pen_id}}))

    def _draw_nib(self, lines: list[str], drawing: NibDrawing) -> dict[str, Any]:
        def done() -> None:
            self._nib_drawing = drawing

        self._launch_framing(lines, "nib_offsets", (MachineState.IDLE,), done)
        return {"machine_state": MachineState.FRAMING.value}

    @property
    def nib_drawing(self) -> NibDrawing | None:
        with self._state_lock:
            drawing = self._nib_drawing
            return drawing if drawing and drawing.profile_id == self._profile.profile_id else None

    def draw_brush_trial(self, brush: BrushConfig) -> dict[str, Any]:
        """Basic strokes with weaker, the given, and stronger thick-and-thin settings."""
        with self._op_lock:
            prof = self._require_calibration_ready()
            if prof.pen.mode != "z":
                raise ValueError("只有步进 Z 笔控能改变落笔深度")
            wanted = brush.model_copy(update={"enabled": True})
            levels = tuple(limited_brush(prof, wanted, strength) for strength in BRUSH_STRENGTHS)
            lines = compile_brush_trial(prof, list(levels))
            self._brush_drawing = None

            def done() -> None:
                self._brush_drawing = BrushDrawing(prof.profile_id, levels)

            self._launch_framing(lines, "brush_trial", (MachineState.IDLE,), done)
            return {"machine_state": MachineState.FRAMING.value}

    @property
    def brush_drawing(self) -> BrushDrawing | None:
        with self._state_lock:
            drawing = self._brush_drawing
            return drawing if drawing and drawing.profile_id == self._profile.profile_id else None

    @property
    def size_drawing(self) -> SizeDrawing | None:
        """Finished size lines, unless the steps have changed since they were drawn."""
        with self._state_lock:
            drawing = self._size_drawing
            if drawing is None or any(self._grbl_settings.get(k) != v for k, v in drawing.steps.items()):
                return None
            return drawing

    @property
    def pen_drawing(self) -> PenDrawing | None:
        with self._state_lock:
            drawing = self._pen_drawing
            if drawing is None or drawing.profile_id != self._profile.profile_id:
                return None
            return drawing

    # ------------------------------------------------------------------
    # Firmware steps
    # ------------------------------------------------------------------

    def write_steps(self, steps: dict[int, float], profile: MachineProfile) -> dict[int, float]:
        """Write ``$100`` / ``$101`` and return what the firmware holds afterwards.

        ``profile`` is the active profile with ``grbl_expected`` already updated, so that reading the
        settings back does not report the new values as those of another machine.
        """
        if not steps or any(k not in STEP_KEYS or not v > 0 for k, v in steps.items()):
            raise ValueError("只能写入大于 0 的 $100 / $101")
        with self._state_lock:
            if self._machine_state != MachineState.IDLE:
                raise MachineStateError(f"写入步数需要写字机空闲（当前 {self._machine_state.value}）")
            if any(k not in self._grbl_settings for k in steps):
                raise ValueError("没有读到固件步数，不能写入；请先重新连接写字机")
        try:
            self.write_grbl_settings({f"${k}": v for k, v in steps.items()}, profile=profile)
        except (RuntimeError, TimeoutError):
            # One of the two may have been stored already: find out what the firmware holds now.
            with self._op_lock:
                self._read_grbl_settings(profile)
            raise
        actual = {k: self.grbl_settings.get(k) for k in steps}
        for key, value in steps.items():
            have = actual[key]
            if have is None or abs(have - value) > 0.002:
                raise RuntimeError(f"写入后读回的 ${key} 是 {have}，与要写入的 {value:g} 不一致")
        return {k: float(v) for k, v in actual.items() if v is not None}


__all__ = [
    "BrushDrawing",
    "FramingKind",
    "NibDrawing",
    "PenDrawing",
    "SizeDrawing",
    "WorkZero",
    "_ControllerCalibrationMixin",
    "changes_coordinates",
    "zero_effect",
]
