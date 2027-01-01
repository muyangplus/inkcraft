"""MachineController: full 13-state MachineState & 9-state JobState GRBL orchestrator."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
import logging
import threading
import time
from typing import Any, Literal

from inkcraft.core.db import Database
from inkcraft.core.events import EventBus
from inkcraft.gcode.compiler import manual_pen_up_commands
from inkcraft.grbl.controller_alignment import _ControllerAlignmentMixin
from inkcraft.grbl.controller_calibration import (
    BrushDrawing,
    FramingKind,
    NibDrawing,
    PenDrawing,
    SizeDrawing,
    WorkZero,
    _ControllerCalibrationMixin,
)
from inkcraft.grbl.controller_connect import _ControllerConnectMixin
from inkcraft.grbl.controller_io import _ControllerIOMixin
from inkcraft.grbl.controller_jobs import _ControllerJobsMixin
from inkcraft.grbl.controller_motion import _ControllerMotionMixin
from inkcraft.grbl.controller_types import (
    LIVE_JOB_STATES,
    ActiveJobContext,
    Attention,
    AttentionKind,
    JobState,
    MachineProfile,
    MachineState,
    MachineStateError,
    Vec3,
    _ActiveJob,
)
from inkcraft.grbl.duplex import sheet_change
from inkcraft.grbl.mock import MockGrblTransport
from inkcraft.grbl.streamer import CharacterCountingStreamer
from inkcraft.grbl.transport import PySerialTransport, SerialTransport
from inkcraft.machine.alignment import AlignmentMark, PaperAlignment

logger = logging.getLogger(__name__)

# A second E-Stop this soon after one has completed is the same press arriving over another channel.
_ESTOP_REPEAT_S = 0.3


class MachineController(
    _ControllerJobsMixin,
    _ControllerMotionMixin,
    _ControllerCalibrationMixin,
    _ControllerAlignmentMixin,
    _ControllerConnectMixin,
    _ControllerIOMixin,
):
    """Thread-safe real-time GRBL controller managing connection, jogging, framing, jobs, and E-Stop."""

    def __init__(
        self,
        event_bus: EventBus,
        db: Database | None = None,
        *,
        mock_speed_multiplier: float = 10.0,
    ) -> None:
        self._bus = event_bus
        self._db = db
        self._mock_speed_multiplier = mock_speed_multiplier

        self._state_lock = threading.RLock()
        self._op_lock = threading.Lock()

        self._machine_state: MachineState = MachineState.DISCONNECTED
        self._framing_return_state: MachineState = MachineState.IDLE
        self._framing_kind: FramingKind = "frame"
        self._work_zero: WorkZero = "unknown"
        self._size_drawing: SizeDrawing | None = None
        self._pen_drawing: PenDrawing | None = None
        self._nib_drawing: NibDrawing | None = None
        self._brush_drawing: BrushDrawing | None = None
        self._zero_pen_id: str | None = None  # see zero_pen_id()
        self._job_state: JobState | None = None
        self._grbl_state: str = "Idle"
        self._base_profile: MachineProfile = MachineProfile()
        self._profile: MachineProfile = self._base_profile
        self._alignment: PaperAlignment | None = None
        self._marks: dict[int, AlignmentMark] = {}
        self._marks_page: tuple[float, float] | None = None
        self._mock: bool = False
        self._port: str = ""

        self._mpos = Vec3()
        self._wpos = Vec3()
        self._wco = Vec3()
        self._raw_wpos = Vec3()
        self._raw_wco = Vec3()
        self._feed: float = 0.0
        self._spindle: float = 0.0
        self._pen_state: Literal["up", "down"] = "up"
        self._buf_planner: int = 15
        self._planner_capacity: int = 15
        self._buf_rx: int = 128
        self._alarm_code: int | None = None
        self._attention: Attention | None = None

        self._transport: SerialTransport | None = None
        self._streamer = CharacterCountingStreamer(rx_buffer=128)
        self._streaming_active = False

        self._rx_cond = threading.Condition(self._state_lock)
        self._welcome_count: int = 0
        self._status_count: int = 0
        self._sync_ok_count: int = 0
        self._sync_error: tuple[int, str] | None = None
        self._sync_capture_active: bool = False
        self._sync_captured_lines: list[str] = []

        self._stop_poll = threading.Event()
        self._poll_wake = threading.Event()
        self._poll_thread: threading.Thread | None = None
        self._worker_thread: threading.Thread | None = None

        self._estop_event = threading.Event()
        self._pause_event = threading.Event()
        self._abort_event = threading.Event()
        self._estop_gate = threading.Lock()
        self._estop_done = threading.Event()
        self._estop_done.set()
        self._estop_finished_at: float = float("-inf")
        # Work Z offset that a soft reset wiped (G92 does not survive it) and still has to be restored.
        self._lost_z_offset: float | None = None
        # GRBL halted on a limit alarm: until a soft reset it ignores everything, even `$X`.
        self._reset_required = False
        self._expect_reset_until: float = float("-inf")

        self._job: ActiveJobContext | None = None
        # Name of what the operator wants to write after the given job, if anything.
        self.next_in_queue: Callable[[str], str | None] = lambda _job_id: None
        self._grbl_settings: dict[int, float] = {}
        self._report_scale: float = 1.0
        self._report_scale_pending: bool = False
        self._view_page_mm: tuple[float, float] | None = None
        self._grbl_version: str = ""

    def _create_transport(
        self, port: str, baud: int, profile: MachineProfile
    ) -> SerialTransport:
        """Transport factory kept on MachineController so tests can monkeypatch MockGrblTransport."""
        if self._mock:
            return MockGrblTransport(
                profile=profile,
                speed_multiplier=self._mock_speed_multiplier,
            )
        return PySerialTransport(port=port, baud=baud)

    @property
    def machine_state(self) -> MachineState:
        with self._state_lock:
            return self._machine_state

    @property
    def job_state(self) -> JobState | None:
        with self._state_lock:
            return self._job_state

    @property
    def profile(self) -> MachineProfile:
        """The profile in force, including the alignment of the current sheet."""
        with self._state_lock:
            return self._profile

    @property
    def transport(self) -> SerialTransport | None:
        return self._transport

    @property
    def streamer(self) -> CharacterCountingStreamer:
        return self._streamer

    def is_busy_with_job(self) -> bool:
        with self._state_lock:
            return self._job is not None and self._job_state in LIVE_JOB_STATES

    def get_status_snapshot(self) -> dict[str, Any]:
        with self._state_lock:
            return {
                "machine_state": self._machine_state.value,
                "job_state": self._job_state.value if self._job_state else None,
                "grbl_state": self._grbl_state,
                "mpos": {
                    "x": round(self._mpos.x, 3),
                    "y": round(self._mpos.y, 3),
                    "z": round(self._mpos.z, 3),
                },
                "wpos": {
                    "x": round(self._wpos.x, 3),
                    "y": round(self._wpos.y, 3),
                    "z": round(self._wpos.z, 3),
                },
                "feed": round(self._feed, 1),
                "pen": self._pen_state,
                "buf": {
                    "planner": self._buf_planner,
                    "rx": self._buf_rx,
                },
                "alarm_code": self._alarm_code,
                "mock": self._mock,
                "port": self._port,
                "page_pos": self._page_pos_snapshot(),
                "report_inches": self._report_scale != 1.0,
                "grbl_version": self._grbl_version,
                "attention": self._attention_snapshot(),
                "work_zero": self._work_zero,
                "aligned": self._alignment is not None,
                "alignment_marks": len(self._marks),
                "framing_kind": (
                    self._framing_kind if self._machine_state == MachineState.FRAMING else None
                ),
            }

    def _raise_attention(self, kind: AttentionKind, message: str) -> None:
        """Call for the operator. For faults, call this *before* changing the machine state.

        One fault reaches us several ways (alarm line, status report, failing worker), so while the
        machine still stands in the reported fault, further reports are the same occurrence.
        """
        with self._state_lock:
            if kind == "fault" and self._current_attention_kind() == "fault":
                return
            self._attention = Attention(kind=kind, message=message)

    def _current_attention_kind(self) -> AttentionKind | None:
        """Kind of the last call if its cause still stands; the state itself says when it is over."""
        att = self._attention
        if att is None:
            return None
        state = self._machine_state
        if state == MachineState.FRAMING:  # A frame check while waiting for paper returns to waiting.
            state = self._framing_return_state
        stands = {
            "paper": state == MachineState.PAPER_CHANGE,
            "flip": state == MachineState.PAPER_CHANGE,
            "pen": state == MachineState.PEN_CHANGE,
            "done": self._job_state == JobState.COMPLETED,
            "fault": state in (MachineState.ALARM, MachineState.ERROR),
        }
        return att.kind if stands[att.kind] else None

    def _attention_snapshot(self) -> dict[str, Any] | None:
        att = self._attention
        if att is None or self._current_attention_kind() is None:
            return None
        return {
            "id": att.attention_id,
            "kind": att.kind,
            "message": att.message,
            "age_s": round(time.monotonic() - att.raised_at, 1),
        }

    def get_active_job_snapshot(self, job_id: str | None = None) -> dict[str, Any] | None:
        with self._state_lock:
            job = self._job
            if job is None:
                return None
            if job_id is not None and job.job_id != job_id:
                return None
            # The sheet to load next; only meaningful while waiting for paper.
            next_page = job.next_page_index if self._job_state == JobState.WAIT_PAPER else None
            return {
                "job_id": job.job_id,
                "layout_id": job.layout_id,
                "job_state": self._job_state.value if self._job_state else JobState.QUEUED.value,
                "page_indices": list(job.page_indices),
                "current_page_index": job.current_page_index,
                "duplex": job.duplex,
                "selection": job.selection,
                "next_page_index": next_page,
                "next_sheet": (
                    sheet_change(job.page_indices, next_page)
                    if job.duplex and next_page is not None
                    else None
                ),
                "progress": dict(job.last_progress) if job.last_progress else None,
                **self._pen_payload(job),
            }

    @property
    def work_zero(self) -> WorkZero:
        with self._state_lock:
            return self._work_zero

    def _page_pos_snapshot(self) -> dict[str, float]:
        px, py = self._machine_to_page(self._wpos.x, self._wpos.y)
        return {"x": round(px, 3), "y": round(py, 3)}

    def _require_idle_connected(self, action: str) -> MachineProfile:
        with self._state_lock:
            if self._machine_state not in (MachineState.IDLE, MachineState.ALARM):
                raise MachineStateError(f"{action}需要空闲状态（当前 {self._machine_state.value}）")
            if self._transport is None or not self._transport.is_open():
                raise MachineStateError("Machine is not connected")
            return self._profile

    def profile_change_blocked(self) -> str | None:
        """Why several profiles may not be replaced now, or None while the machine is at rest."""
        with self._state_lock:
            state = self._machine_state
            if self.is_busy_with_job():
                return "写字机有正在进行或暂停的作业，请等书写结束或中止作业后再导入"
            if state == MachineState.DISCONNECTED:
                return None
            if state in (MachineState.ALARM, MachineState.ESTOPPED, MachineState.ERROR):
                if self._transport is None or not self._transport.is_open():
                    return None  # connecting failed, so there is no machine to disturb
                return "写字机处于报警、急停或通信出错状态，请先排查并解锁，或断开连接后再导入"
            if state != MachineState.IDLE or self._grbl_state != "Idle":
                return "写字机正在动作，请等它停下后再导入"
            return None

    @contextmanager
    def profile_change(self) -> Iterator[None]:
        """Keep jobs, motion and connecting out while profiles are replaced. E-Stop still works:
        it never waits for ``_op_lock``."""
        if not self._op_lock.acquire(blocking=False):
            raise MachineStateError("写字机正在动作，请等它停下后再导入")
        try:
            reason = self.profile_change_blocked()
            if reason is not None:
                raise MachineStateError(reason)
            yield
        finally:
            self._op_lock.release()

    def update_active_profile(self, profile: MachineProfile) -> bool:
        """Apply updated `MachineProfile` parameters immediately when idle/paused on the same profile."""
        with self._state_lock:
            if (
                self._machine_state == MachineState.DISCONNECTED
                or self.is_busy_with_job()
                or self._profile.profile_id != profile.profile_id
            ):
                return False
            moved = self._adopt_profile(profile)
            if not self._streaming_active:
                eff_buf = profile.rx_buffer
                if profile.stream_mode == "char_count" and self._buf_rx > profile.rx_buffer:
                    eff_buf = min(self._buf_rx, max(profile.rx_buffer, 256))
                self._streamer = CharacterCountingStreamer(
                    rx_buffer=eff_buf,
                    max_lines=1 if profile.stream_mode == "line" else None,
                )
            if self._transport is not None and hasattr(self._transport, "profile"):
                self._transport.profile = profile  # type: ignore[union-attr]
            if moved:
                self._nib_drawing = None
        if moved:
            self._invalidate_alignment("机台档案的坐标设置已修改")
        self._publish_status()
        return True

    def estop(self) -> dict[str, Any]:
        """Highest-priority idempotent E-Stop: bypasses _op_lock, sends 0x18 + safe pen lift."""
        with self._estop_gate:
            in_progress = not self._estop_done.is_set()
            repeated = (
                self._machine_state == MachineState.ESTOPPED
                and time.monotonic() - self._estop_finished_at < _ESTOP_REPEAT_S
            )
            if not in_progress and not repeated:
                self._estop_done.clear()
        if in_progress or repeated:
            # The workbench sends every E-Stop over two channels. GRBL has been reset already, and
            # resetting it again would cut the pen lift short.
            self._estop_done.wait(timeout=2.0)
            return {"machine_state": self.machine_state.value}
        try:
            return self._estop_once()
        finally:
            self._estop_finished_at = time.monotonic()
            self._estop_done.set()

    def _require_no_estop_since(self, finished_at: float) -> None:
        """Refuse what was asked for before an E-Stop but had to wait for another operation.

        Homing and unlocking are allowed after an E-Stop, so the machine state does not tell.
        """
        if self._estop_finished_at != finished_at or not self._estop_done.is_set():
            raise MachineStateError("已急停：请确认安全后重新操作")

    def _estop_once(self) -> dict[str, Any]:
        self._estop_event.set()
        self._abort_event.set()

        with self._state_lock:
            # An operation that was just starting may have cleared these before it let go of the lock.
            self._estop_event.set()
            self._abort_event.set()
            transport = self._transport
            prof = self._profile
            welcome_before = self._welcome_count
            job = self._job
            breakpoint_ = self._snapshot_breakpoint()
            # Capture Z offset & pen state BEFORE sending 0x18 so status updates cannot race.
            if self._lost_z_offset is None and abs(self._wco.z) >= 1e-4:
                self._lost_z_offset = self._wco.z
            has_z_offset = self._lost_z_offset is not None
            pen_was_down = self._pen_state == "down"
            z_before = self._wpos.z
            brush_trial = self._framing_kind == "brush_trial"
            if self._machine_state == MachineState.DISCONNECTED or transport is None:
                return {"machine_state": self._machine_state.value}
            # Lock out new motion right away, not only once GRBL has answered.
            self._machine_state = MachineState.ESTOPPED
            self._attention = None  # Whoever pressed E-Stop is already at the machine.
            job_was_live = job is not None and self._job_state in LIVE_JOB_STATES
            if job_was_live:
                self._job_state = JobState.ABORTED

        transport.clear_tx_queue()
        self._send_soft_reset(transport)
        self._set_work_zero("unknown", "急停会清除 0 点")

        with self._rx_cond:
            self._streamer.reset()
            self._streaming_active = False
            self._rx_cond.notify_all()

        deadline = time.monotonic() + 0.8
        with self._rx_cond:
            while self._welcome_count == welcome_before and time.monotonic() < deadline:
                self._rx_cond.wait(timeout=0.05)
            got_welcome = self._welcome_count > welcome_before

        if got_welcome and prof.pen.mode == "z":
            try:
                transport.send_line("$X")
                if not has_z_offset:
                    # Soft reset preserves MPos.z while clearing G92; moving directly to z_up_mm
                    # guarantees pen lift without over-traveling past the upper stop if already up.
                    transport.send_line("G90")
                    transport.send_line(f"G0 Z{float(prof.pen.z_up_mm):.3f}")
                elif pen_was_down:
                    # Lift *towards* z_up: on machines where +Z lowers the pen
                    # (e.g. Z0 = up, Z4.5 = down) a blind "+Z" would drive into the paper.
                    delta = float(prof.pen.z_up_mm - prof.pen.z_down_mm)
                    if prof.pen.brush.enabled or brush_trial:
                        # The pen may be part of the way up already: do not run into the upper stop.
                        # The last reported height can be out of date, hence the lower limit.
                        share = (float(prof.pen.z_up_mm) - z_before) / delta if delta else 1.0
                        delta *= min(1.0, max(0.6, share))
                    safe_lift = delta if abs(delta) > 1e-6 else 4.0
                    transport.send_line("G91")
                    transport.send_line(f"G0 Z{safe_lift:.3f}")
                    transport.send_line("G90")
            except Exception as exc:
                logger.warning("Z failsafe lift on E-Stop raised: %s", exc)

        with self._state_lock:
            self._machine_state = MachineState.ESTOPPED if got_welcome else MachineState.ERROR
            self._pen_state = "up"
            self._alarm_code = 3

        if job is not None and job_was_live and self._db is not None:
            try:
                self._db.update_job(
                    job.job_id,
                    state=JobState.ABORTED.value,
                    error_message="Emergency stop triggered",
                )
            except Exception:
                # The machine has stopped; a full disk must not turn that into a failed E-Stop.
                logger.exception("Could not record the E-Stop")
        self._save_breakpoint(breakpoint_)

        if job is not None and job_was_live:
            self._bus.publish(
                "job.event",
                {
                    "job_id": job.job_id,
                    "event": "estop",
                    "page_index": job.current_page_index,
                    "message": "已触发急停（0x18 软复位 + 安全抬笔），请检查笔尖后手动解锁",
                },
            )
        self._bus.publish(
            "alarm",
            {
                "code": "ESTOP",
                "message": "急停已触发：已发送 0x18 软复位并确保抬笔，请检查写字机与纸面后点击解锁",
                "severity": "critical",
            },
        )
        self._publish_status()
        return {"machine_state": self.machine_state.value}

    def unlock(self) -> dict[str, Any]:
        self._estop_done.wait(timeout=2.0)
        estops_seen = self._estop_finished_at
        with self._op_lock:
            with self._state_lock:
                self._require_no_estop_since(estops_seen)
                if self._machine_state not in (
                    MachineState.ALARM,
                    MachineState.ESTOPPED,
                    MachineState.IDLE,
                ):
                    raise MachineStateError(
                        f"Cannot unlock in state {self._machine_state.value}"
                    )
                if self._transport is None or not self._transport.is_open():
                    raise MachineStateError("Machine is not connected")
                prof = self._profile
                self._estop_event.clear()
                self._abort_event.clear()
                self._pause_event.clear()

            if self._worker_thread is not None and self._worker_thread.is_alive():
                self._worker_thread.join(timeout=1.5)

            self._reset_after_limit_alarm()
            self._send_sync_lines(["$X"], timeout=2.0)
            self._query_status_sync(timeout=0.5)
            self._restore_z_offset()
            with self._state_lock:
                need_scale_probe = self._report_scale_pending and self._grbl_state == "Idle"
            if need_scale_probe:
                self._read_grbl_settings(prof)
            self._send_sync_lines(manual_pen_up_commands(prof), timeout=2.0)
            self._query_status_sync(timeout=0.5)

            with self._state_lock:
                if not self._estop_event.is_set() and self._machine_state != MachineState.ERROR:
                    self._alarm_code = None
                    self._pen_state = "up"
                    self._machine_state = MachineState.IDLE
            self._publish_status()
            return {"machine_state": self.machine_state.value}


__all__ = [
    "ActiveJobContext",
    "JobState",
    "MachineController",
    "MachineProfile",
    "MachineState",
    "MachineStateError",
    "Vec3",
    "_ActiveJob",
]
