"""Interactive motion, jogging, pen control, zeroing, homing, macros, and framing mixin."""

from __future__ import annotations

import logging
import math
import re
import time
from typing import Any, Literal

from inkcraft.api.schemas import ComposedPage
from inkcraft.gcode.compiler import (
    ABSOLUTE_MM,
    compile_frame_gcode,
    manual_pen_up_commands,
    map_page_to_machine,
    pen_down_commands,
    pen_up_commands,
    split_custom_gcode,
)
from inkcraft.grbl.controller_calibration import changes_coordinates
from inkcraft.grbl.controller_types import RESET_ANSWER_S, MachineState, MachineStateError
from inkcraft.grbl.streamer import CharacterCountingStreamer
from inkcraft.machine.alignment import check_travel
from inkcraft.machine.geometry import (
    check_machine_target,
    distance_to_workspace,
    page_delta_to_machine,
)

logger = logging.getLogger(__name__)

# Changing the X/Y zero point half-way through a page would shift the rest of it.
_XY_ZERO_LOCKED = "本页还没写完，不能更改 X/Y 零点或步数，否则后面的内容会整体偏移；换笔后可重设 Z 零点"
_Z_ZERO_RE = re.compile(r"\s*G92\s*Z\s*[-+]?[\d.]+\s*", re.IGNORECASE)


def _require_finite(*values: float | None) -> None:
    """NaN passes every limit check, because comparing with it is always false."""
    if not all(math.isfinite(v) for v in values if v is not None):
        raise ValueError("坐标与速度必须是有限的数字")


class _ControllerMotionMixin:
    """Manual positioning, pen test/calibration, homing, raw console, macros, and frame check."""

    def run_macro(self, index: int) -> dict[str, Any]:
        """Run one of the profile's user macros (pen is lifted first)."""
        with self._state_lock:
            macros = list(self._profile.macros)
        if not 0 <= index < len(macros):
            raise ValueError(f"宏 #{index + 1} 不存在")
        lines = split_custom_gcode(macros[index].gcode)
        if not lines:
            raise ValueError(f"宏「{macros[index].name}」为空")
        with self._op_lock:
            prof = self._require_idle_connected("执行宏")
            try:
                captured = self._send_sync_lines(
                    [*manual_pen_up_commands(prof, include_dwell=False), *lines, *ABSOLUTE_MM],
                    timeout=10.0,
                    capture=True,
                )
            except Exception:
                for line in lines:  # Unknown how far it got: assume the worst.
                    self._note_operator_command(line, accepted=False)
                raise
            for line in lines:
                self._note_operator_command(line)
            self._wait_grbl_idle(timeout=30.0)
            self._query_status_sync(timeout=0.5)
        self._publish_status()
        return {"macro": macros[index].name, "lines": lines, "responses": captured}

    def jog(
        self, dx: float, dy: float, feed: float | None = None, dz: float = 0.0
    ) -> dict[str, Any]:
        with self._op_lock:
            with self._state_lock:
                if self._machine_state not in (
                    MachineState.IDLE,
                    MachineState.JOGGING,
                    MachineState.PEN_CHANGE,
                ):
                    raise MachineStateError(f"Cannot jog in state {self._machine_state.value}")
                if self._transport is None or not self._transport.is_open():
                    raise MachineStateError("Machine is not connected")
                prof = self._profile
                _require_finite(dx, dy, dz, feed)
                # Jog arrows are expressed in page directions (↓ = towards the paper bottom).
                dx, dy = page_delta_to_machine(float(dx), float(dy), prof)
                has_xy = abs(dx) > 1e-9 or abs(dy) > 1e-9
                if has_xy:
                    target_x = self._wpos.x + dx
                    target_y = self._wpos.y + dy
                    has_machine_limits = (
                        (20 not in self._grbl_settings and 22 not in self._grbl_settings)
                        or int(self._grbl_settings.get(20, 0)) == 1
                        or int(self._grbl_settings.get(22, 0)) == 1
                    )
                    if has_machine_limits:
                        bound_err = check_machine_target(prof, target_x, target_y)
                        if bound_err is not None:
                            cur_dist = distance_to_workspace(prof, self._wpos.x, self._wpos.y)
                            new_dist = distance_to_workspace(prof, target_x, target_y)
                            # Never trap a carriage outside bounds if the jog moves back toward the workspace.
                            if not (cur_dist > 0.0 and new_dist < cur_dist - 1e-6):
                                msg = f"点动{bound_err}"
                                self._bus.publish(
                                    "alarm", {"code": "SOFT_LIMIT", "message": msg, "severity": "warn"}
                                )
                                raise ValueError(msg)
                    else:
                        # No homing / no firmware soft limits ($20=0, $22=0): allow free positioning
                        # to align with the paper corner before setting zero, guarding only single-step size.
                        max_span = max(float(prof.workspace_mm.x), float(prof.workspace_mm.y)) + 10.0
                        if abs(dx) > max_span or abs(dy) > max_span:
                            msg = f"单步点动位移 ({dx:.1f}, {dy:.1f}) 超出单次最大允许行程 {max_span:.0f} mm"
                            self._bus.publish(
                                "alarm", {"code": "SOFT_LIMIT", "message": msg, "severity": "warn"}
                            )
                            raise ValueError(msg)

                jog_feed = int(round(max(60.0, float(feed or prof.jog_feed))))
                axes = f"X{dx:.3f} Y{dy:.3f}"
                if abs(float(dz)) > 1e-9:
                    if prof.pen.mode != "z":
                        raise ValueError("仅步进 Z 轴笔控支持 Z 点动")
                    axes += f" Z{float(dz):.3f}"
                    jog_feed = min(jog_feed, int(round(max(60.0, prof.pen.z_feed))))
                if self._is_legacy_grbl():
                    # GRBL 0.9 has no `$J=`: plain relative move, then back to absolute.
                    cmds = [f"G91 G21 G1 {axes} F{jog_feed}", "G90"]
                else:
                    cmds = [f"$J=G91 G21 {axes} F{jog_feed}"]

            # Wait for GRBL's immediate `ok` (queued in planner, ~5 ms) before waking status
            # polling so a preempting `?` cannot read stale `Idle` before the jog even starts.
            self._send_sync_lines(cmds, timeout=2.0)
            with self._state_lock:
                if self._machine_state == MachineState.IDLE:
                    self._machine_state = MachineState.JOGGING
            self._publish_status()
            return {"accepted": True, "legacy": len(cmds) > 1}

    def jog_cancel(self) -> dict[str, Any]:
        transport = self._transport
        if transport is not None and transport.is_open():
            transport.send_realtime(b"\x85")
        return {"accepted": True}

    def zero(self, axes: list[str] | None = None) -> dict[str, Any]:
        axes = [a.upper() for a in axes or ["X", "Y"]]
        z_only = set(axes) == {"Z"}
        parts = [f"{a}0" for a in axes if a in ("X", "Y", "Z")]
        command = f"G92 {' '.join(parts or ['X0', 'Y0'])}"
        with self._op_lock:
            if changes_coordinates(command):
                self._forbid_with_aligned_job("重新设 0 点")
            with self._state_lock:
                if self._machine_state not in (MachineState.IDLE, MachineState.PEN_CHANGE):
                    raise MachineStateError(
                        f"Cannot zero axes in state {self._machine_state.value}"
                    )
                if self._machine_state == MachineState.PEN_CHANGE and not z_only:
                    raise MachineStateError(_XY_ZERO_LOCKED)
                prof = self._profile

            if not z_only:  # The height to be called zero is the one the pen is at now.
                self._send_sync_lines(manual_pen_up_commands(prof, include_dwell=False), timeout=2.0)
            try:
                self._send_sync_lines([command], timeout=2.0)
            except TimeoutError:
                self._note_operator_command(command, accepted=False)
                raise
            if not self._estop_event.is_set():
                self._note_operator_command(command)
            self._wait_grbl_idle(timeout=1.5)
            self._query_status_sync(timeout=0.5)
            with self._state_lock:
                if not z_only:
                    self._pen_state = "up"
                wpos = {
                    "x": round(self._wpos.x, 3),
                    "y": round(self._wpos.y, 3),
                    "z": round(self._wpos.z, 3),
                }
            self._publish_status()
            return {"wpos": wpos}

    def set_pen(
        self,
        state: Literal["up", "down"],
        *,
        override_cmd: str | None = None,
        override_z_mm: float | None = None,
        override_z_feed: float | None = None,
    ) -> dict[str, Any]:
        with self._op_lock:
            with self._state_lock:
                if self._machine_state not in (
                    MachineState.IDLE,
                    MachineState.PAUSED,
                    MachineState.PEN_CHANGE,
                    MachineState.PAPER_CHANGE,
                ):
                    raise MachineStateError(
                        f"Cannot toggle pen in state {self._machine_state.value}"
                    )
                prof = self._profile

            if override_z_mm is not None:
                z_val = float(override_z_mm)
                if state == "up":
                    cmds = [f"G0 Z{z_val:.3f}".rstrip("0").rstrip(".")]
                else:
                    zf = int(round(max(60.0, float(override_z_feed or prof.pen.z_feed))))
                    cmds = [f"G1 Z{z_val:.3f} F{zf}"]
                if prof.pen.dwell_ms > 0:
                    cmds.append(f"G4 P{prof.pen.dwell_ms / 1000.0:.3f}".rstrip("0").rstrip("."))
            elif override_cmd and override_cmd.strip():
                clean_cmd = CharacterCountingStreamer.clean_line(override_cmd.strip())
                if not clean_cmd:
                    raise ValueError("Invalid pen calibration command")
                cmds = [clean_cmd]
                if prof.pen.dwell_ms > 0:
                    cmds.append(f"G4 P{prof.pen.dwell_ms / 1000.0:.3f}".rstrip("0").rstrip("."))
            else:
                cmds = pen_up_commands(prof) if state == "up" else pen_down_commands(prof)

            self._send_sync_lines([*ABSOLUTE_MM, *cmds], timeout=2.0)
            self._wait_grbl_idle(timeout=2.0)
            with self._state_lock:
                self._pen_state = state
            self._publish_status()
            return {"pen": state}

    def goto_zero(self, feed: float | None = None) -> dict[str, Any]:
        """Lift pen safely and rapid-return to current work origin (WPos X0 Y0)."""
        return self.move_to(0.0, 0.0, feed=feed, pen_up=True)

    def move_to(
        self,
        x: float,
        y: float,
        *,
        feed: float | None = None,
        pen_up: bool = True,
        space: Literal["machine", "page"] = "machine",
    ) -> dict[str, Any]:
        """Safely lift pen (default) and move to absolute work (or page) coordinate `(x, y)` in mm."""
        tx, ty = float(x), float(y)
        _require_finite(tx, ty, feed)
        with self._op_lock:
            with self._state_lock:
                if self._machine_state not in (
                    MachineState.IDLE,
                    MachineState.PEN_CHANGE,
                    MachineState.PAPER_CHANGE,
                ):
                    raise MachineStateError(
                        f"Cannot move to coordinate in state {self._machine_state.value}"
                    )
                if self._transport is None or not self._transport.is_open():
                    raise MachineStateError("Machine is not connected")
                prof = self._profile
                if space == "page":
                    tx, ty = self._page_to_machine(tx, ty)
                bound_err = check_machine_target(prof, tx, ty)
                if bound_err is not None:
                    msg = f"目标坐标：{bound_err}"
                    self._bus.publish(
                        "alarm", {"code": "SOFT_LIMIT", "message": msg, "severity": "warn"}
                    )
                    raise ValueError(msg)

            cmds = manual_pen_up_commands(prof) if pen_up else list(ABSOLUTE_MM)
            move_feed = int(round(max(60.0, float(feed or prof.feed_travel))))
            cmds.append(f"G0 X{tx:.3f} Y{ty:.3f} F{move_feed}")
            self._send_sync_lines(cmds, timeout=6.0)
            self._wait_grbl_idle(timeout=12.0)
            self._query_status_sync(timeout=0.5)
            with self._state_lock:
                if pen_up:
                    self._pen_state = "up"
                wpos = {
                    "x": round(self._wpos.x, 3),
                    "y": round(self._wpos.y, 3),
                    "z": round(self._wpos.z, 3),
                }
            self._publish_status()
            return {"wpos": wpos, "target": {"x": round(tx, 3), "y": round(ty, 3)}}

    def move_to_start(
        self,
        page: ComposedPage,
        breakpoint_stroke: tuple[int, tuple[float, float]] | None = None,
        *,
        shift: tuple[float, float] = (0.0, 0.0),
    ) -> dict[str, Any]:
        """Lift pen and move to next writing start point (paused breakpoint or page first stroke).

        ``breakpoint_stroke`` is ``(stroke index, machine XY)`` of an interrupted job's breakpoint.
        ``shift`` compensates the nib offset of the pen that draws the first stroke of the page.
        """
        with self._op_lock:
            with self._state_lock:
                if self._machine_state not in (
                    MachineState.IDLE,
                    MachineState.PAUSED,
                    MachineState.PEN_CHANGE,
                    MachineState.PAPER_CHANGE,
                ):
                    raise MachineStateError(
                        f"Cannot move to writing start in state {self._machine_state.value}"
                    )
                if self._transport is None or not self._transport.is_open():
                    raise MachineStateError("Machine is not connected")
                prof = self._profile
                if self._alignment is not None:
                    self._alignment.check_page(float(page.width_mm), float(page.height_mm))

                if self._machine_state in (MachineState.PAUSED, MachineState.PEN_CHANGE) and self._job is not None:
                    s_idx = self._job.resume_stroke_idx
                    tx, ty = self._job.current_compiled.stroke_start_xy.get(
                        s_idx,
                        (self._job.saved_wpos["x"], self._job.saved_wpos["y"]),
                    )
                    source = "resume_breakpoint"
                elif breakpoint_stroke is not None:
                    s_idx, (tx, ty) = breakpoint_stroke
                    self._view_page_mm = (float(page.width_mm), float(page.height_mm))
                    source = "resume_breakpoint"
                else:
                    first_stroke = next(
                        ((idx, st) for idx, st in enumerate(page.strokes) if len(st.pts) >= 4),
                        None,
                    )
                    if first_stroke is None:
                        raise ValueError("当前页无有效书写笔画，无法移动至书写起点")
                    s_idx, st = first_stroke
                    tx, ty = map_page_to_machine(
                        float(st.pts[0]),
                        float(st.pts[1]),
                        page.width_mm,
                        page.height_mm,
                        prof,
                    )
                    tx, ty = tx + shift[0], ty + shift[1]
                    self._view_page_mm = (float(page.width_mm), float(page.height_mm))
                    source = "page_first_stroke"

                bound_err = check_machine_target(prof, tx, ty)
                if bound_err is not None:
                    msg = f"书写起点：{bound_err}"
                    self._bus.publish(
                        "alarm", {"code": "SOFT_LIMIT", "message": msg, "severity": "warn"}
                    )
                    raise ValueError(msg)

            move_feed = int(round(max(60.0, float(prof.feed_travel))))
            cmds = manual_pen_up_commands(prof)
            cmds.append(f"G0 X{tx:.3f} Y{ty:.3f} F{move_feed}")
            self._send_sync_lines(cmds, timeout=6.0)
            self._wait_grbl_idle(timeout=12.0)
            self._query_status_sync(timeout=0.5)
            with self._state_lock:
                self._pen_state = "up"
                wpos = {
                    "x": round(self._wpos.x, 3),
                    "y": round(self._wpos.y, 3),
                    "z": round(self._wpos.z, 3),
                }
            self._publish_status()
            return {
                "wpos": wpos,
                "target": {"x": round(tx, 3), "y": round(ty, 3)},
                "source": source,
                "stroke_index": s_idx,
            }

    def home(self) -> dict[str, Any]:
        """Run GRBL `$H` hardware homing cycle and ensure pen is lifted cleanly."""
        self._estop_done.wait(timeout=2.0)
        estops_seen = self._estop_finished_at
        with self._op_lock:
            with self._state_lock:
                self._require_no_estop_since(estops_seen)
                if self._machine_state not in (
                    MachineState.IDLE,
                    MachineState.ALARM,
                    MachineState.ESTOPPED,
                ):
                    raise MachineStateError(f"Cannot home in state {self._machine_state.value}")
                if self._transport is None or not self._transport.is_open():
                    raise MachineStateError("Machine is not connected")
                if 22 in self._grbl_settings and int(self._grbl_settings[22]) == 0:
                    raise ValueError(
                        "当前固件未启用硬件回零 ($22=0，无物理限位开关)；请通过点动对准纸张原点后点击「设为 0 点」"
                    )
                prof = self._profile
                was_idle = self._machine_state == MachineState.IDLE
                self._estop_event.clear()
                self._abort_event.clear()
                self._pause_event.clear()

            if self._worker_thread is not None and self._worker_thread.is_alive():
                self._worker_thread.join(timeout=1.5)

            self._reset_after_limit_alarm()
            if was_idle:
                self._send_sync_lines(manual_pen_up_commands(prof), timeout=2.0)
            self._set_work_zero("unknown", "回零会改变 0 点")
            self._send_sync_lines(["$H"], timeout=20.0)
            self._wait_grbl_idle(timeout=20.0)
            self._send_sync_lines(manual_pen_up_commands(prof), timeout=2.0)
            self._query_status_sync(timeout=0.5)
            with self._state_lock:
                if not self._estop_event.is_set() and self._machine_state != MachineState.ERROR:
                    self._alarm_code = None
                    self._pen_state = "up"
                    self._machine_state = MachineState.IDLE
                    self._lost_z_offset = None  # Meaningless once the machine position is re-referenced.
                wpos = {
                    "x": round(self._wpos.x, 3),
                    "y": round(self._wpos.y, 3),
                    "z": round(self._wpos.z, 3),
                }
                mpos = {
                    "x": round(self._mpos.x, 3),
                    "y": round(self._mpos.y, 3),
                    "z": round(self._mpos.z, 3),
                }
            self._publish_status()
            return {"machine_state": self.machine_state.value, "wpos": wpos, "mpos": mpos}

    def send_raw_command(self, command: str) -> dict[str, Any]:
        """Execute a single interactive GRBL/G-code tuning command safely and return captured lines."""
        raw = str(command or "").strip()
        if not raw or "\n" in raw or "\r" in raw:
            raise ValueError("仅支持单行 GRBL 指令")
        cmd = CharacterCountingStreamer.clean_line(raw)
        if not cmd:
            raise ValueError("指令为空或非法")
        if cmd.upper() == "$X" and (self.machine_state == MachineState.ESTOPPED or self._reset_required):
            # A bare `$X` would leave the E-Stop flags and the lost Z zero behind, and GRBL does not
            # even read it after a limit alarm.
            self.unlock()
            with self._state_lock:
                wpos = {k: round(getattr(self._wpos, k), 3) for k in ("x", "y", "z")}
            return {"command": cmd, "ok": True, "responses": [], "wpos": wpos}

        with self._op_lock:
            with self._state_lock:
                if self._machine_state not in (
                    MachineState.IDLE,
                    MachineState.PAUSED,
                    MachineState.PEN_CHANGE,
                    MachineState.PAPER_CHANGE,
                    MachineState.ALARM,
                    MachineState.ESTOPPED,
                ):
                    raise MachineStateError(
                        f"Cannot send raw command in state {self._machine_state.value}"
                    )
                if self._transport is None or not self._transport.is_open():
                    raise MachineStateError("Machine is not connected")
                if changes_coordinates(cmd):
                    self._forbid_with_aligned_job("改变 0 点或步数")
                if self._machine_state in (MachineState.PAUSED, MachineState.PEN_CHANGE) and (
                    changes_coordinates(cmd) or ("G92" in cmd.upper() and not _Z_ZERO_RE.fullmatch(cmd))
                ):
                    raise MachineStateError(_XY_ZERO_LOCKED)
                estopped = self._machine_state == MachineState.ESTOPPED
                if estopped and (not cmd.startswith("$") or cmd.upper().startswith(("$J", "$H"))):
                    raise MachineStateError("已急停：请先解锁，再发送会让写字机动作的指令")

            self._reset_after_limit_alarm()
            if cmd.upper().startswith(("$RST", "$C")):
                with self._state_lock:  # GRBL restarts itself on these.
                    self._expect_reset_until = time.monotonic() + RESET_ANSWER_S
            try:
                captured = self._send_sync_lines(
                    [cmd], timeout=5.0, capture=True, while_estopped=estopped
                )
            except TimeoutError:
                self._note_operator_command(cmd, accepted=False)
                raise
            if estopped or not self._estop_event.is_set():
                self._note_operator_command(cmd)
            if cmd.upper().startswith("$RST"):
                self._read_grbl_settings(self._profile)
            if self.machine_state not in (MachineState.ALARM, MachineState.ESTOPPED):
                self._wait_grbl_idle(timeout=6.0)
            self._query_status_sync(timeout=0.5)
            with self._state_lock:
                if cmd.upper() == "$X" and self._grbl_state == "Idle":
                    self._alarm_code = None
                    self._machine_state = MachineState.IDLE
                wpos = {
                    "x": round(self._wpos.x, 3),
                    "y": round(self._wpos.y, 3),
                    "z": round(self._wpos.z, 3),
                }
            self._publish_status()
            return {"command": cmd, "ok": True, "responses": captured, "wpos": wpos}

    def frame_check(
        self,
        bbox: list[float],
        *,
        page_width_mm: float = 210.0,
        page_height_mm: float = 297.0,
    ) -> dict[str, Any]:
        with self._op_lock:
            with self._state_lock:
                if self._machine_state not in (MachineState.IDLE, MachineState.PAPER_CHANGE):
                    raise MachineStateError(
                        f"Frame check requires IDLE or PAPER_CHANGE state (current: {self._machine_state.value})"
                    )
                prof = self._profile
                alignment = self._alignment
            self._require_fresh_zero()
            if alignment is not None:
                alignment.check_page(page_width_mm, page_height_mm)
                x0, y0, x1, y1 = bbox
                check_travel(
                    prof,
                    [
                        map_page_to_machine(x, y, page_width_mm, page_height_mm, prof)
                        for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))
                    ],
                )

            lines = compile_frame_gcode(
                bbox,
                prof,
                page_width_mm=page_width_mm,
                page_height_mm=page_height_mm,
            )
            self._launch_framing(lines, "frame", (MachineState.IDLE, MachineState.PAPER_CHANGE))
            return {"machine_state": MachineState.FRAMING.value, "bbox": list(bbox)}
