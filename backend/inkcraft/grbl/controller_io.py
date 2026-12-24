"""Serial RX/TX streaming, synchronous command helpers, and status polling for MachineController."""

from __future__ import annotations

from dataclasses import replace
import logging
import re
import time
from typing import Any

from inkcraft.gcode.compiler import CompiledGcode, pen_up_commands
from inkcraft.grbl.controller_types import (
    LIVE_JOB_STATES,
    RESET_ANSWER_S,
    ActiveJobContext,
    JobState,
    MachineProfile,
    MachineState,
    MachineStateError,
    Vec3,
)
from inkcraft.grbl.parser import GrblStatus, parse_grbl_line
from inkcraft.grbl.streamer import CharacterCountingStreamer
from inkcraft.grbl.transport import SerialTransport
from inkcraft.machine.geometry import machine_to_page, page_to_machine

logger = logging.getLogger(__name__)

# GRBL answers every `?` within milliseconds unless the link or the board is gone.
_SILENCE_TIMEOUT_S = 30.0
# ALARM:1 (hard limit) and ALARM:2 (soft limit) make GRBL wait for a soft reset.
_LIMIT_ALARMS = (1, 2)
_VERSION_RE = re.compile(r"Grbl\s+([0-9]+\.[0-9]+[a-z]?)", re.IGNORECASE)


class _StallDetector:
    """Notices that GRBL will never acknowledge what it was sent, e.g. after an unseen reboot.

    A long line keeps GRBL in ``Run``; being idle, or silent, with lines outstanding does not end.
    """

    def __init__(self, ctrl: Any) -> None:
        self._ctrl = ctrl
        self._acked = -2
        self._reports = -1
        self._since = self._heard = time.monotonic()

    def check(self) -> None:
        ctrl = self._ctrl
        now = time.monotonic()
        with ctrl._state_lock:
            acked = ctrl._streamer.last_acked_line
            reports = ctrl._status_count
            waiting = ctrl._grbl_state == "Idle" and not ctrl._streamer.is_drained
        if reports != self._reports:
            self._reports, self._heard = reports, now
        if acked != self._acked or not waiting:
            self._acked, self._since = acked, now
        if now - min(self._since, self._heard) > _SILENCE_TIMEOUT_S:
            raise TimeoutError("写字机长时间没有响应，可能已重启或断电；请检查后解锁并重新设 0 点")


class _ControllerIOMixin:
    """Low-level GRBL serial RX/TX streaming, status parsing, and polling mixin."""

    def _deterministic_standstill_lift(
        self, saved_wpos: dict[str, float], prof: MachineProfile
    ) -> None:
        transport = self._transport
        if transport is None or not transport.is_open():
            return
        with self._state_lock:
            if self._estop_event.is_set():
                return  # it lifts the pen itself; another reset would cut that short
            welcome_before = self._welcome_count
            if abs(self._wco.z) >= 1e-4:
                self._lost_z_offset = self._wco.z

        transport.clear_tx_queue()
        self._send_soft_reset(transport)
        with self._rx_cond:
            self._streamer.reset()
            self._streaming_active = False

        deadline = time.monotonic() + 1.0
        with self._rx_cond:
            while self._welcome_count == welcome_before and time.monotonic() < deadline:
                self._rx_cond.wait(timeout=0.05)

        if self._estop_event.is_set():
            return

        cmds = [
            "$X",
            "G21",
            "G90",
            f"G92 X{saved_wpos['x']:.3f} Y{saved_wpos['y']:.3f}",
        ]
        self._send_sync_lines(cmds, timeout=3.0)
        self._restore_z_offset()
        self._send_sync_lines(pen_up_commands(prof), timeout=3.0)
        self._wait_grbl_idle(timeout=2.0)

    def _send_soft_reset(self, transport: SerialTransport) -> None:
        with self._state_lock:
            self._expect_reset_until = time.monotonic() + RESET_ANSWER_S
            self._reset_required = False
        transport.send_realtime(b"\x18")

    def _feed_hold(self) -> None:
        with self._state_lock:
            # After the reset of an E-Stop a hold would only keep the pen from being lifted.
            if self._transport is not None and not self._estop_event.is_set():
                self._transport.send_realtime(b"!")

    def _reset_after_limit_alarm(self) -> None:
        """Soft-reset GRBL if a limit alarm halted it, which `$X` alone cannot undo."""
        transport = self._transport
        if transport is None:
            return
        with self._state_lock:
            if not self._reset_required or not self._estop_done.is_set():
                return  # an E-Stop resets GRBL itself, and a second reset would cut its pen lift short
            welcome_before = self._welcome_count
            if self._lost_z_offset is None and abs(self._wco.z) >= 1e-4:
                self._lost_z_offset = self._wco.z
        transport.clear_tx_queue()
        self._send_soft_reset(transport)
        deadline = time.monotonic() + 1.5
        with self._rx_cond:
            self._streamer.reset()
            self._streaming_active = False
            while (
                self._welcome_count == welcome_before
                and not self._estop_event.is_set()
                and time.monotonic() < deadline
            ):
                self._rx_cond.wait(timeout=0.05)

    def _handle_board_restart(self) -> None:
        """The control board rebooted by itself (power dip, interference) and forgot everything.

        Its queue, its zero point and possibly its position are gone, so a job cannot go on.
        """
        breakpoint_ = self._snapshot_breakpoint()
        with self._rx_cond:
            job = self._job if self.is_busy_with_job() else None
            # A reboot, unlike a soft reset, also clears the machine position. The pen has not moved,
            # so its last known work height tells where Z zero is now.
            offset = self._wco.z if self._lost_z_offset is None else self._lost_z_offset
            work_z = self._mpos.z - offset
            self._lost_z_offset = -work_z if self._profile.pen.mode == "z" else None
            self._streamer.reset()
            self._streaming_active = False
            self._reset_required = False
            self._alarm_code = None
            if self._machine_state != MachineState.ESTOPPED:
                self._raise_attention("fault", "写字机控制板意外重启，零点已丢失，请检查供电")
                self._machine_state = MachineState.ALARM
            self._rx_cond.notify_all()
        self._save_breakpoint(breakpoint_)
        self._set_work_zero("unknown", "控制板已重启")
        self._fail_live_job("Control board restarted")
        message = "写字机控制板意外重启（可能是供电不稳或干扰），零点已丢失。请检查供电后解锁，并重新设 0 点"
        if job is not None:
            message += "；作业已停止，之后可从断点续写"
            self._bus.publish(
                "job.event",
                {
                    "job_id": job.job_id,
                    "event": "alarm",
                    "page_index": job.current_page_index,
                    "code": "BOARD_RESTART",
                    "message": message,
                },
            )
        self._bus.publish(
            "alarm", {"code": "BOARD_RESTART", "message": message, "severity": "critical"}
        )
        self._publish_status()

    def _restore_z_offset(self) -> None:
        """Put back the work Z zero a soft reset wiped, so that pen heights mean the same again."""
        lost = self._lost_z_offset
        if lost is None or self._estop_event.is_set():
            return
        # The machine position survives the reset, unlike the offset.
        self._wait_grbl_idle(timeout=2.0)
        self._send_sync_lines(["G21", f"G92 Z{self._mpos.z - lost:.3f}"], timeout=2.0)
        if self._estop_event.is_set():
            return
        self._wait_grbl_idle(timeout=2.0)
        self._query_status_sync(timeout=0.5)
        self._lost_z_offset = None

    def _halt_motion(self, prof: MachineProfile) -> None:
        """Feed-hold whatever is being streamed, drop GRBL's queue, and lift the pen.

        The caller has set the abort event, so the streaming thread stops feeding lines.
        """
        self._feed_hold()
        if self._worker_thread is not None and self._worker_thread.is_alive():
            self._worker_thread.join(timeout=2.0)
        self._wait_grbl_states(("Hold:0", "Idle"), timeout=2.0)
        self._query_status_sync(timeout=0.4)
        with self._state_lock:
            wpos = {"x": self._wpos.x, "y": self._wpos.y, "z": self._wpos.z}
        self._deterministic_standstill_lift(wpos, prof)

    def _stream_lines(
        self,
        lines: list[str],
        *,
        is_job: bool,
        start_line: int = 0,
        compiled: CompiledGcode | None = None,
        job: ActiveJobContext | None = None,
    ) -> bool:
        """Stream G-code lines using strict 128B CharacterCountingStreamer."""
        transport = self._transport
        if transport is None or not transport.is_open():
            return False

        with self._rx_cond:
            self._streamer.reset()
            self._streaming_active = True
            self._sync_error = None

        total = len(lines)
        idx = max(0, start_line)
        last_progress_ts = 0.0
        stall = _StallDetector(self)

        try:
            while idx < total:
                if self._stream_interrupted(is_job):
                    return False
                with self._state_lock:
                    if self._sync_error is not None:
                        code, msg = self._sync_error
                        raise RuntimeError(f"GRBL error:{code} ({msg})")
                stall.check()

                cleaned = CharacterCountingStreamer.clean_line(lines[idx])
                if not cleaned:
                    idx += 1
                    continue

                with self._rx_cond:
                    # Checked and sent under one lock, which an E-Stop takes before its reset:
                    # a line queued after the reset would still move the machine.
                    if self._stream_interrupted(is_job):
                        return False
                    if self._streamer.can_send(cleaned):
                        self._streamer.on_sent(idx, cleaned)
                        self._update_pen_state_from_cmd(cleaned)
                        transport.send_line(cleaned)
                        idx += 1
                    else:
                        self._rx_cond.wait(timeout=0.02)

                if is_job and job is not None and compiled is not None:
                    now = time.monotonic()
                    if now - last_progress_ts >= 0.2:
                        acked = max(0, self._streamer.last_acked_line)
                        self._publish_job_progress(job, compiled, acked)
                        last_progress_ts = now

            while True:
                if self._stream_interrupted(is_job):
                    return False
                with self._rx_cond:
                    if self._sync_error is not None:
                        code, msg = self._sync_error
                        raise RuntimeError(f"GRBL error:{code} ({msg})")
                    if self._streamer.is_drained:
                        break
                    self._rx_cond.wait(timeout=0.02)
                stall.check()

                if is_job and job is not None and compiled is not None:
                    now = time.monotonic()
                    if now - last_progress_ts >= 0.2:
                        acked = max(0, self._streamer.last_acked_line)
                        self._publish_job_progress(job, compiled, acked)
                        last_progress_ts = now

            return True
        finally:
            with self._rx_cond:
                self._streaming_active = False

    def _stream_interrupted(self, is_job: bool) -> bool:
        if self._estop_event.is_set() or self._abort_event.is_set():
            return True
        if is_job and self._pause_event.is_set():
            return True
        with self._state_lock:
            return self._machine_state in (
                MachineState.ALARM,
                MachineState.ESTOPPED,
                MachineState.ERROR,
                MachineState.DISCONNECTED,
            )

    def _wait_motion_done(self, *, is_job: bool) -> bool:
        """Wait until GRBL has executed everything it acknowledged, however long that takes.

        Returns False when interrupted. A full planner of long, slow lines can take minutes, so
        only silence from GRBL counts as a failure.
        """
        last_report = time.monotonic()
        while not self._stream_interrupted(is_job):
            with self._state_lock:
                before = self._status_count
            self._query_status_sync(timeout=0.15)
            with self._state_lock:
                reported = self._status_count != before
                idle = self._grbl_state == "Idle"
            now = time.monotonic()
            if reported:
                if idle:
                    return not self._stream_interrupted(is_job)
                last_report = now
            elif now - last_report > _SILENCE_TIMEOUT_S:
                raise TimeoutError("写字机长时间没有响应，无法确认是否写完")
            time.sleep(0.02)
        return False

    def _update_pen_state_from_cmd(self, cmd: str) -> None:
        upper = cmd.upper()
        with self._state_lock:
            prof = self._profile
            if prof.pen.mode != "z":
                if upper.startswith("M5"):
                    self._pen_state = "up"
                elif upper.startswith("M3") or upper.startswith("M4"):
                    self._pen_state = "down"
            else:
                if "Z" in upper and not upper.startswith(("G91", "$")):
                    try:
                        z_part = upper.split("Z", 1)[1].split()[0]
                        z = float(z_part)
                        d_up = abs(z - prof.pen.z_up_mm)
                        d_down = abs(z - prof.pen.z_down_mm)
                        self._pen_state = "up" if d_up <= d_down else "down"
                    except Exception:
                        pass

    def _send_sync_lines(
        self,
        lines: list[str],
        timeout: float = 3.0,
        *,
        capture: bool = False,
        while_estopped: bool = False,
    ) -> list[str]:
        """Send lines one at a time, each after the previous ``ok``.

        An E-Stop ends the exchange: nothing more is sent, unless ``while_estopped`` is set for
        queries that cannot move the machine.
        """

        def stopped() -> bool:
            return self._estop_event.is_set() and not while_estopped

        transport = self._transport
        if transport is None or not transport.is_open():
            raise MachineStateError("Machine is not connected")
        with self._rx_cond:
            if capture:
                self._sync_captured_lines = []
                self._sync_capture_active = True
        try:
            for raw in lines:
                cmd = CharacterCountingStreamer.clean_line(raw)
                if not cmd:
                    continue
                with self._rx_cond:
                    if stopped():  # under the lock, so that nothing follows the reset of an E-Stop
                        return []
                    before = self._sync_ok_count
                    self._sync_error = None
                    self._update_pen_state_from_cmd(cmd)
                    transport.send_line(cmd)
                deadline = time.monotonic() + timeout
                with self._rx_cond:
                    while (
                        self._sync_ok_count == before
                        and self._sync_error is None
                        and not stopped()
                        and time.monotonic() < deadline
                    ):
                        self._rx_cond.wait(timeout=0.05)
                    if stopped():
                        return []
                    if self._sync_error is not None:
                        code, msg = self._sync_error
                        self._sync_error = None
                        raise RuntimeError(f"GRBL rejected '{cmd}': error:{code} ({msg})")
                    if self._sync_ok_count == before:
                        raise TimeoutError(f"Timed out waiting for 'ok' after '{cmd}'")
            with self._rx_cond:
                return list(self._sync_captured_lines) if capture else []
        finally:
            if capture:
                with self._rx_cond:
                    self._sync_capture_active = False

    def _query_status_sync(self, timeout: float = 0.5) -> None:
        transport = self._transport
        if transport is None or not transport.is_open():
            return
        with self._rx_cond:
            before = self._status_count
        transport.send_realtime(b"?")
        deadline = time.monotonic() + timeout
        with self._rx_cond:
            while self._status_count == before and time.monotonic() < deadline:
                self._rx_cond.wait(timeout=0.02)

    def _wait_grbl_states(self, target_states: tuple[str, ...], timeout: float = 3.0) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self._estop_event.is_set():
                return False
            self._query_status_sync(timeout=0.15)
            with self._state_lock:
                if self._grbl_state in target_states:
                    return True
            time.sleep(0.02)
        return False

    def _wait_grbl_idle(self, timeout: float = 10.0) -> bool:
        return self._wait_grbl_states(("Idle",), timeout=timeout)

    def _handle_serial_log(self, direction: str, line: str) -> None:
        self._bus.publish("serial.log", {"dir": direction, "line": line})

    def _handle_disconnect(self, reason: str) -> None:
        self._save_breakpoint(self._snapshot_breakpoint())
        self._set_work_zero("unknown", "连接已断开")
        with self._state_lock:
            self._raise_attention("fault", "与写字机的连接断开了，请检查 USB 线和电源")
            self._machine_state = MachineState.ERROR
            if self._job is not None and self._job_state not in (
                JobState.COMPLETED,
                JobState.ABORTED,
                JobState.FAILED,
            ):
                self._job_state = JobState.FAILED
                if self._db is not None:
                    self._db.update_job(
                        self._job.job_id,
                        state=JobState.FAILED.value,
                        error_message=f"Serial disconnected: {reason}",
                    )
        with self._rx_cond:
            self._rx_cond.notify_all()
        self._bus.publish(
            "alarm",
            {
                "code": "SERIAL_DISCONNECT",
                "message": f"串口连接异常断开: {reason}",
                "severity": "critical",
            },
        )
        self._publish_status()

    def _is_resetting(self) -> bool:
        """Whether an alarm is just the side effect of our own soft reset."""
        return (
            self._estop_event.is_set()
            or self._abort_event.is_set()
            or (self._pause_event.is_set() and self._machine_state == MachineState.HOLDING)
        )

    def _handle_rx_line(self, line: str) -> None:
        parsed = parse_grbl_line(line)

        if parsed.kind == "status" and parsed.status is not None:
            self._apply_status(parsed.status)
            return

        if parsed.kind == "ok":
            with self._rx_cond:
                if self._streaming_active:
                    self._streamer.on_ok()
                else:
                    self._sync_ok_count += 1
                self._rx_cond.notify_all()
            return

        if parsed.kind == "welcome":
            ver = _VERSION_RE.search(parsed.raw)
            reset = not self._is_resetting() and self.machine_state not in (
                MachineState.CONNECTING,
                MachineState.DISCONNECTED,
            )
            with self._rx_cond:
                self._welcome_count += 1
                if ver:
                    self._grbl_version = ver.group(1)
                restarted = (
                    time.monotonic() > self._expect_reset_until
                    and self._machine_state
                    not in (
                        MachineState.DISCONNECTED,
                        MachineState.CONNECTING,
                        MachineState.ESTOPPED,
                        MachineState.ERROR,
                    )
                )
                self._rx_cond.notify_all()
            if restarted:
                self._handle_board_restart()
            elif reset:  # GRBL reset itself, as `$C` makes it do, and G92 does not survive that.
                self._set_work_zero("unknown", "控制板已复位")
            return

        if parsed.kind == "error":
            code = parsed.code or 0
            msg = parsed.message
            with self._rx_cond:
                if self._streaming_active:
                    bad_line = self._streamer.on_error()
                    self._sync_error = (code, f"line {bad_line}: {msg}")
                else:
                    self._sync_error = (code, msg)
                self._rx_cond.notify_all()
            self._bus.publish(
                "alarm",
                {"code": code, "message": f"GRBL 错误 error:{code} — {msg}", "severity": "warn"},
            )
            return

        if parsed.kind == "alarm":
            code = parsed.code or 0
            msg = parsed.message
            suppressed = self._is_resetting()
            breakpoint_ = None if suppressed else self._snapshot_breakpoint()
            with self._rx_cond:
                self._alarm_code = code
                self._grbl_state = "Alarm"
                if code in _LIMIT_ALARMS:
                    self._reset_required = True
                    msg += "。解锁会使零点丢失，请重新设 0 点"
                else:
                    # GRBL resets itself after e.g. a failed homing cycle and greets us again.
                    self._expect_reset_until = time.monotonic() + RESET_ANSWER_S
                if not suppressed and self._machine_state != MachineState.ESTOPPED:
                    self._raise_attention("fault", f"写字机报警 ALARM:{code}，{msg}")
                    self._machine_state = MachineState.ALARM
                job = self._job
                self._rx_cond.notify_all()
            if suppressed:
                return
            self._set_work_zero("unknown", "报警后位置可能不准")
            self._save_breakpoint(breakpoint_)
            self._fail_live_job(f"GRBL ALARM:{code}")
            self._bus.publish(
                "alarm",
                {"code": code, "message": f"GRBL 报警 ALARM:{code} — {msg}", "severity": "critical"},
            )
            if job is not None:
                self._bus.publish(
                    "job.event",
                    {
                        "job_id": job.job_id,
                        "event": "alarm",
                        "page_index": job.current_page_index,
                        "code": code,
                        "message": f"GRBL ALARM:{code} — {msg}",
                    },
                )
            self._publish_status()
            return

        if parsed.kind in {"setting", "message", "other"} and parsed.raw:
            with self._rx_cond:
                if self._sync_capture_active and len(self._sync_captured_lines) < 256:
                    self._sync_captured_lines.append(parsed.raw)

    # ------------------------------------------------------------------
    # Page <-> machine helpers
    # ------------------------------------------------------------------

    def _page_dims(self) -> tuple[float, float]:
        if self._alignment is not None:
            return self._alignment.page_w, self._alignment.page_h
        job = self._job
        if job is not None:
            comp = job.current_compiled
            if comp.page_w_mm > 0 and comp.page_h_mm > 0:
                return comp.page_w_mm, comp.page_h_mm
        if self._view_page_mm is not None:
            return self._view_page_mm
        return float(self._profile.workspace_mm.x), float(self._profile.workspace_mm.y)

    def _page_to_machine(self, x: float, y: float) -> tuple[float, float]:
        w, h = self._page_dims()
        return page_to_machine(x, y, w, h, self._profile)

    def _parking_to_machine(self, x: float, y: float) -> tuple[float, float]:
        """Parking places belong to the machine: they do not follow a sheet that lies askew."""
        w, h = self._page_dims()
        return page_to_machine(x, y, w, h, self._base_profile)

    def _machine_to_page(self, mx: float, my: float) -> tuple[float, float]:
        w, h = self._page_dims()
        job = self._job
        if job is not None and job.loaded_pen is not None and self._job_state in LIVE_JOB_STATES:
            dx, dy = job.current_compiled.pen_shifts.get(job.loaded_pen, (0.0, 0.0))
            mx, my = mx - dx, my - dy
        return machine_to_page(mx, my, w, h, self._profile)

    @staticmethod
    def _scaled(vec: tuple[float, float, float] | None, k: float) -> tuple[float, float, float] | None:
        if vec is None or k == 1.0:
            return vec
        return (vec[0] * k, vec[1] * k, vec[2] * k)

    def _apply_status(self, st: GrblStatus) -> None:
        state_changed = False
        breakpoint_ = self._snapshot_breakpoint() if st.state == "Alarm" else None
        raw_mpos = st.mpos
        raw_wpos = st.wpos
        raw_wco = st.wco
        with self._rx_cond:
            if raw_wco is not None:
                self._raw_wco = Vec3(x=raw_wco[0], y=raw_wco[1], z=raw_wco[2])
            if raw_mpos is not None:
                self._raw_mpos = Vec3(x=raw_mpos[0], y=raw_mpos[1], z=raw_mpos[2])
                if raw_wpos is None:
                    self._raw_wpos = Vec3(
                        x=raw_mpos[0] - self._raw_wco.x,
                        y=raw_mpos[1] - self._raw_wco.y,
                        z=raw_mpos[2] - self._raw_wco.z,
                    )
            if raw_wpos is not None:
                self._raw_wpos = Vec3(x=raw_wpos[0], y=raw_wpos[1], z=raw_wpos[2])
                if raw_mpos is None:
                    self._raw_mpos = Vec3(
                        x=raw_wpos[0] + self._raw_wco.x,
                        y=raw_wpos[1] + self._raw_wco.y,
                        z=raw_wpos[2] + self._raw_wco.z,
                    )

            k = self._report_scale
            scaled = (
                replace(
                    st,
                    mpos=self._scaled(raw_mpos, k),
                    wpos=self._scaled(raw_wpos, k),
                    wco=self._scaled(raw_wco, k),
                    feed=st.feed * k,
                )
                if k != 1.0
                else st
            )
            self._grbl_state = scaled.state
            self._feed = scaled.feed
            self._spindle = scaled.spindle
            if scaled.wco is not None:
                self._wco = Vec3(x=scaled.wco[0], y=scaled.wco[1], z=scaled.wco[2])
            if scaled.mpos is not None:
                self._mpos = Vec3(x=scaled.mpos[0], y=scaled.mpos[1], z=scaled.mpos[2])
                if scaled.wpos is None:
                    self._wpos = Vec3(
                        x=scaled.mpos[0] - self._wco.x,
                        y=scaled.mpos[1] - self._wco.y,
                        z=scaled.mpos[2] - self._wco.z,
                    )
            if scaled.wpos is not None:
                self._wpos = Vec3(x=scaled.wpos[0], y=scaled.wpos[1], z=scaled.wpos[2])
                if scaled.mpos is None:
                    self._mpos = Vec3(
                        x=scaled.wpos[0] + self._wco.x,
                        y=scaled.wpos[1] + self._wco.y,
                        z=scaled.wpos[2] + self._wco.z,
                    )
            if scaled.planner_avail is not None:
                self._buf_planner = scaled.planner_avail
            if scaled.rx_avail is not None:
                self._buf_rx = scaled.rx_avail

            if self._profile.pen.mode == "servo":
                self._pen_state = (
                    "down" if (scaled.spindle > 0.5 or "S" in scaled.accessories) else "up"
                )
            elif self._profile.pen.mode == "laser":
                self._pen_state = "down" if scaled.spindle > 0.5 else "up"
            else:
                z = self._mpos.z if scaled.wpos is None else self._wpos.z
                d_up = abs(z - self._profile.pen.z_up_mm)
                d_down = abs(z - self._profile.pen.z_down_mm)
                self._pen_state = "up" if d_up <= d_down else "down"

            if self._machine_state == MachineState.JOGGING and scaled.state == "Idle":
                self._machine_state = MachineState.IDLE
                state_changed = True
            elif (
                scaled.state == "Alarm"
                and not self._is_resetting()
                and self._machine_state
                not in (
                    MachineState.ALARM,
                    MachineState.ESTOPPED,
                    MachineState.DISCONNECTED,
                    MachineState.HOLDING,
                )
            ):
                self._raise_attention("fault", "写字机报警并已锁定，请到机器旁检查")
                self._machine_state = MachineState.ALARM
                state_changed = True

            self._status_count += 1
            self._rx_cond.notify_all()

        if state_changed:
            if self.machine_state == MachineState.ALARM:
                self._set_work_zero("unknown", "报警后位置可能不准")
                self._save_breakpoint(breakpoint_)
                self._fail_live_job("GRBL reported Alarm state")
            self._publish_status()

    def _publish_status(self) -> None:
        self._poll_wake.set()
        self._bus.publish("machine.status", self.get_status_snapshot())

    def _poll_loop(self) -> None:
        while not self._stop_poll.is_set():
            transport = self._transport
            if transport is None or not transport.is_open():
                break
            with self._state_lock:
                st = self._machine_state
                active_hz = max(2.0, min(20.0, float(self._profile.status_hz)))

            is_active = st in (
                MachineState.RUNNING,
                MachineState.JOGGING,
                MachineState.FRAMING,
                MachineState.HOLDING,
                MachineState.CONNECTING,
            )
            interval = (1.0 / active_hz) if is_active else 0.5
            try:
                transport.send_realtime(b"?")
            except Exception as exc:
                logger.debug("Status poll probe skipped: %s", exc)
            self._bus.publish("machine.status", self.get_status_snapshot())
            self._poll_wake.clear()
            self._poll_wake.wait(timeout=interval)
