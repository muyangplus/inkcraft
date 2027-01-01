"""Job lifecycle state machine, checkpointing, and progress streaming for MachineController."""

from __future__ import annotations

import logging
import threading
import time
from typing import Any

from inkcraft.core.db import Database
from inkcraft.gcode.compiler import CompiledGcode, manual_pen_up_commands, pen_up_commands
from inkcraft.gcode.pens import PenRun, pen_info
from inkcraft.grbl.controller_types import (
    LIVE_JOB_STATES,
    ActiveJobContext,
    AttentionKind,
    BreakpointSnapshot,
    JobState,
    MachineProfile,
    MachineState,
    MachineStateError,
)
from inkcraft.grbl.duplex import sheet_change
from inkcraft.grbl.resume import locate_resume_point

logger = logging.getLogger(__name__)

# Persist a breakpoint at least this often while strokes are being drawn.
_CHECKPOINT_STROKES = 20
_CHECKPOINT_INTERVAL_S = 1.0


def _paper_call(done: int, following: int, sheet: dict[str, Any] | None, also: str) -> tuple[AttentionKind, str]:
    """What to call the operator with when page index ``following`` needs another sheet or side."""
    if sheet is None or sheet["side"] == "front":
        return "paper", f"第 {done + 1} 页已写完，请换上第 {following + 1} 页的纸{also}"
    if sheet["flip"]:
        return "flip", f"正面已全部写完，请把整叠纸左右翻面{also}；背面从第 {following + 1} 页开始写"
    front = sheet["sheet_page_index"] + 1
    return "paper", f"第 {done + 1} 页（背面）已写完，请放上第 {front} 页那张纸，空白面朝上{also}"


def _pen_call(payload: dict[str, Any]) -> str:
    """What to call the operator with when the machine waits at the pen-change position."""
    if payload["pen_change"]:
        return f"请换上「{payload['pen']['name']}」笔"
    return "已移到换笔位，请更换笔芯"


class _ControllerJobsMixin:
    """Writing job start/pause/pen-change/resume/paper-ready/abort and progress tracking."""

    def start_job(
        self,
        job_id: str,
        layout_id: str,
        compiled_pages: dict[int, CompiledGcode],
        page_indices: list[int],
        start_page_index: int = 0,
        *,
        recover_from_stroke: int | None = None,
        duplex: bool = False,
        selection: list[int] | None = None,
        keep_zero: bool = False,
        pens: list[dict[str, Any]] | None = None,
        history: dict[str, str | None] | None = None,
        zero_pen_id: str | None = None,
    ) -> dict[str, Any]:
        """Start writing; ``recover_from_stroke`` continues an interrupted page.

        ``history`` holds the names (and the continued job) to keep with the record of this job.

        Recovery never auto-zeroes: the operator has already re-zeroed on the paper corner and
        may have moved the pen over the breakpoint since. ``pens`` are those of a multi-colour
        layout; the workbench has told the operator which one to put in first.

        ``zero_pen_id`` is the pen the pages were compiled for, see ``zero_pen_id()``.

        For ``duplex``, ``page_indices`` must already be in ``duplex_order``.

        ``selection`` is what ``compiled_pages`` was reduced to, to be kept with the job. With
        ``keep_zero`` a zero point set before is not replaced: the pen rests at the parking place, not
        at the corner of the sheet.
        """
        with self._op_lock:
            with self._state_lock:
                if self._machine_state != MachineState.IDLE:
                    raise MachineStateError(
                        f"Cannot start job in state {self._machine_state.value}"
                    )
                if not page_indices:
                    raise ValueError("page_indices cannot be empty")
                for p in page_indices:
                    if p not in compiled_pages:
                        raise ValueError(f"Compiled G-code missing for page {p}")
                start_pos = (
                    page_indices.index(start_page_index)
                    if start_page_index in page_indices
                    else 0
                )
                prof = self._profile
                alignment = self._alignment
                # A new zero here would move the sheet away from where it was just measured.
                auto_zero = recover_from_stroke is None and self.zeroes_on_start(prof, keep_zero=keep_zero)
                if not auto_zero:
                    self._require_fresh_zero()
                current = alignment.alignment_id if alignment is not None else None
                if any(compiled_pages[p].alignment_id != current for p in page_indices):
                    raise MachineStateError("准备过程中纸张对位发生了变化，请核对后重新开始")
                if alignment is not None:
                    self._require_no_offset_gcode(prof)
                if zero_pen_id is not None and zero_pen_id != self.zero_pen_id(
                    zero_pen_id, auto_zero=auto_zero
                ):
                    raise MachineStateError("准备过程中 0 点发生了变化，请核对后重新开始")
                start_stroke = recover_from_stroke or 0
                first_page = compiled_pages[page_indices[start_pos]]
                if start_stroke != 0 and start_stroke not in first_page.stroke_to_line:
                    raise ValueError(f"起始笔画 {start_stroke} 超出本页范围")

                job = ActiveJobContext(
                    job_id=job_id,
                    layout_id=layout_id,
                    profile_id=prof.profile_id,
                    compiled_pages=compiled_pages,
                    page_indices=list(page_indices),
                    duplex=duplex,
                    current_pos_in_list=start_pos,
                    resume_line_idx=first_page.stroke_to_line.get(start_stroke, 0) if start_stroke else 0,
                    resume_stroke_idx=start_stroke,
                    aligned=alignment is not None,
                    selection=selection,
                    pens=list(pens or []),
                )
                job.loaded_pen = job.pen_at_breakpoint()
                self._job = job
                if zero_pen_id is not None:
                    self._zero_pen_id = zero_pen_id
                self._streamer.reset()  # A stale acknowledged line must not pass for this page's.
                self._job_state = JobState.PREPARING
                self._machine_state = MachineState.RUNNING
                self._estop_event.clear()
                self._pause_event.clear()
                self._abort_event.clear()

            if self._db is not None:
                self._db.create_job(
                    job_id=job_id,
                    layout_id=layout_id,
                    profile_id=prof.profile_id,
                    state=JobState.STREAMING.value,
                    page_indices=job.page_indices,
                    duplex=duplex,
                    current_page_index=job.current_page_index,
                    aligned=job.aligned,
                    selection=selection,
                    **(history or {}),
                )
                if recover_from_stroke is not None:
                    # A second interruption before any progress must not lose the breakpoint.
                    self._db.save_checkpoint(
                        job_id=job_id,
                        page_index=job.current_page_index,
                        stroke_index=start_stroke,
                        line_acked=job.resume_line_idx,
                    )

            with self._state_lock:
                # An E-Stop or alarm during the setup has already given the job its final state.
                if not self._is_interrupted():
                    self._job_state = JobState.STREAMING
                stopped_as = None if self._job_state == JobState.STREAMING else self._job_state
            if stopped_as is not None:
                if self._db is not None:
                    self._db.update_job(job_id, state=stopped_as.value)
                return {"job_id": job_id, "job_state": stopped_as.value}

            self._bus.publish(
                "job.event",
                {
                    "job_id": job_id,
                    "event": "started",
                    "page_index": job.current_page_index,
                    "message": (
                        f"从第 {job.current_page_index + 1} 页第 {start_stroke + 1} 笔断点续写"
                        if start_stroke
                        else f"开始书写第 {job.current_page_index + 1} 页"
                    ),
                    **self._pen_payload(job),
                },
            )
            if auto_zero:
                # 自动设置原点: the pen's current position becomes the work origin.
                try:
                    self._send_sync_lines(["G92 X0 Y0"], timeout=2.0)
                    if not self._estop_event.is_set():
                        self._set_work_zero("set", "开始时自动置零")
                        self._zero_pen_id = zero_pen_id
                    self._query_status_sync(timeout=0.3)
                except Exception:
                    with self._state_lock:
                        if self._machine_state == MachineState.RUNNING:
                            self._machine_state = MachineState.IDLE
                        self._job_state = JobState.FAILED
                        self._job = None
                    if self._db is not None:
                        self._db.update_job(job_id, state=JobState.FAILED.value, error_message="G92 auto-zero failed")
                    self._publish_status()
                    raise
            if start_stroke:
                try:
                    self._approach_stroke(first_page, start_stroke, prof)
                except Exception as exc:
                    with self._state_lock:
                        if self._machine_state == MachineState.RUNNING:
                            self._machine_state = MachineState.IDLE
                        self._job_state = JobState.FAILED
                        self._job = None
                    if self._db is not None:
                        self._db.update_job(
                            job_id, state=JobState.FAILED.value, error_message=f"Recovery approach failed: {exc}"
                        )
                    self._publish_status()
                    raise
            if self._estop_event.is_set():
                return {"job_id": job_id, "job_state": JobState.ABORTED.value}
            self._publish_status()
            self._launch_job_stream_thread(start_line=job.resume_line_idx)
            return {"job_id": job_id, "job_state": JobState.STREAMING.value}

    def _approach_stroke(self, compiled: CompiledGcode, stroke: int, prof: Any) -> None:
        """Replay the page preamble (units, custom start G-code), then travel pen-up to ``stroke``."""
        x, y = compiled.stroke_start_xy[stroke]
        cmds = compiled.lines[: compiled.stroke_to_line[0]]
        cmds += pen_up_commands(prof)
        cmds.append(f"G0 X{x:.3f} Y{y:.3f} F{int(round(prof.feed_travel))}")
        self._send_sync_lines(cmds, timeout=5.0)
        self._wait_grbl_idle(timeout=12.0)

    # ------------------------------------------------------------------
    # Pens of a multi-colour job
    # ------------------------------------------------------------------

    def _pen_payload(self, job: ActiveJobContext) -> dict[str, Any]:
        """The pen in use or, while the job is halted, the one it needs to go on.

        ``pen_change`` tells whether that is a different pen from the one in the holder.
        """
        with self._state_lock:
            if self._job_state == JobState.WAIT_PAPER:
                needed = job.pen_of_next_page()
            elif self._job_state in (JobState.PAUSED, JobState.PEN_CHANGE):
                needed = job.pen_at_breakpoint()
            else:
                needed = job.loaded_pen
            info = pen_info(job.pens, needed) if needed is not None else None
            return {"pen": info, "pen_change": info is not None and needed != job.loaded_pen}

    def _wait_for_next_pen(self, job: ActiveJobContext, compiled: CompiledGcode, run: PenRun) -> None:
        """One pen has drawn all its strokes of the page and rests at the pen-change position.

        Runs in the streaming thread, which must not take ``_op_lock``: whoever pauses the job
        holds it while waiting for this thread to end.
        """
        line = compiled.stroke_to_line[run.first_stroke]
        with self._state_lock:
            if self._stream_interrupted(is_job=True):
                return  # Whoever interrupted the job determines its breakpoint.
            wpos = {
                "x": round(self._wpos.x, 3),
                "y": round(self._wpos.y, 3),
                "z": round(self._wpos.z, 3),
            }
        # Written before the job can be resumed, so that it never overwrites what comes after.
        if self._db is not None:
            self._db.save_checkpoint(
                job_id=job.job_id,
                page_index=job.current_page_index,
                stroke_index=run.first_stroke,
                line_acked=line,
                wpos=wpos,
            )
            self._db.update_job(job.job_id, state=JobState.PEN_CHANGE.value)
        with self._state_lock:
            if self._stream_interrupted(is_job=True):
                return
            job.resume_stroke_idx = run.first_stroke
            job.resume_line_idx = line
            job.last_checkpoint_stroke = run.first_stroke
            job.saved_wpos = wpos
            self._machine_state = MachineState.PEN_CHANGE
            self._job_state = JobState.PEN_CHANGE
            self._pen_state = "up"
            payload = self._pen_payload(job)
            self._raise_attention("pen", _pen_call(payload))
        pen = payload["pen"]
        self._bus.publish(
            "job.event",
            {
                "job_id": job.job_id,
                "event": "pen_change_ready",
                "page_index": job.current_page_index,
                "message": f"请换上「{pen['name']}」笔后点击继续" if pen else "请换笔后点击继续",
                **payload,
            },
        )
        self._publish_status()

    # ------------------------------------------------------------------
    # Breakpoints of interrupted jobs (E-Stop, alarm, abort, lost connection)
    # ------------------------------------------------------------------

    def _snapshot_breakpoint(self) -> BreakpointSnapshot | None:
        """Capture the stream position. Must run before anything resets GRBL or the streamer."""
        with self._state_lock:
            job = self._job
            if (
                job is None
                or self._job_state != JobState.STREAMING
                or self._machine_state not in (MachineState.RUNNING, MachineState.HOLDING)
            ):
                return None
            acked = self._streamer.last_acked_line
            if acked < job.stream_start_line:
                return None  # Nothing of this stream was executed: the previous breakpoint stands.
            return BreakpointSnapshot(
                job_id=job.job_id,
                page_index=job.current_page_index,
                compiled=job.current_compiled,
                start_line=job.stream_start_line,
                acked_line=acked,
                wpos={"x": self._wpos.x, "y": self._wpos.y, "z": self._wpos.z},
                planner_blocks=self._planner_capacity,
            )

    def _save_breakpoint(self, snap: BreakpointSnapshot | None) -> None:
        """Persist ``snap``. Never raises: it runs inside E-Stop and disconnect handling."""
        db: Database | None = self._db
        if snap is None or db is None:
            return
        try:
            stroke, line = locate_resume_point(
                snap.compiled,
                snap.acked_line,
                (snap.wpos["x"], snap.wpos["y"]),
                start_line=snap.start_line,
                planner_blocks=snap.planner_blocks,
            )
            db.save_checkpoint(
                job_id=snap.job_id,
                page_index=snap.page_index,
                stroke_index=stroke,
                line_acked=line,
                wpos={k: round(v, 3) for k, v in snap.wpos.items()},
            )
        except Exception as exc:
            logger.warning("Could not save breakpoint of %s: %s", snap.job_id, exc)

    def _fail_live_job(self, reason: str) -> None:
        """An alarm ends the job for good: GRBL dropped its queue and may have lost steps."""
        with self._state_lock:
            job = self._job
            if job is None or self._job_state not in LIVE_JOB_STATES:
                return
            self._job_state = JobState.FAILED
        if self._db is not None:
            self._db.update_job(job.job_id, state=JobState.FAILED.value, error_message=reason)

    def _enter_sleep(self) -> None:
        """文件完成后自动休眠: `$SLP` de-energises steppers (soft-reset to wake)."""
        try:
            self._send_sync_lines(["$SLP"], timeout=3.0)
            self._bus.publish(
                "alarm",
                {"code": "SLEEP", "message": "书写完成，机器已进入休眠（断开重连即可唤醒）", "severity": "info"},
            )
        except Exception as exc:
            logger.warning("$SLP after job failed: %s", exc)

    def pause_job(self, job_id: str | None = None) -> dict[str, Any]:
        with self._op_lock:
            with self._state_lock:
                job = self._require_job(job_id)
                if self._machine_state == MachineState.PAUSED:
                    return {
                        "job_state": JobState.PAUSED.value,
                        "machine_state": MachineState.PAUSED.value,
                    }
                if self._machine_state != MachineState.RUNNING:
                    raise MachineStateError(
                        f"Cannot pause job in state {self._machine_state.value}"
                    )
                self._machine_state = MachineState.HOLDING
                self._pause_event.set()
                prof = self._profile

            with self._rx_cond:
                self._rx_cond.notify_all()
            self._publish_status()

            self._feed_hold()

            if self._worker_thread is not None and self._worker_thread.is_alive():
                self._worker_thread.join(timeout=2.0)

            self._wait_grbl_states(("Hold:0", "Idle"), timeout=2.5)
            self._query_status_sync(timeout=0.5)

            with self._state_lock:
                saved_wpos = {
                    "x": round(self._wpos.x, 3),
                    "y": round(self._wpos.y, 3),
                    "z": round(self._wpos.z, 3),
                }
                compiled = job.current_compiled
                job.saved_wpos = saved_wpos
                job.resume_stroke_idx, job.resume_line_idx = locate_resume_point(
                    compiled,
                    self._streamer.last_acked_line,
                    (saved_wpos["x"], saved_wpos["y"]),
                    start_line=job.stream_start_line,
                    planner_blocks=self._planner_capacity,
                )

            self._deterministic_standstill_lift(saved_wpos, prof)

            with self._state_lock:
                if self._is_interrupted():
                    return {
                        "job_state": self._job_state.value if self._job_state else JobState.ABORTED.value,
                        "machine_state": self._machine_state.value,
                    }
                self._machine_state = MachineState.PAUSED
                self._job_state = JobState.PAUSED
                self._pen_state = "up"

            if self._db is not None:
                self._db.update_job(
                    job.job_id,
                    state=JobState.PAUSED.value,
                    last_stroke_index=job.resume_stroke_idx,
                    last_line_acked=job.resume_line_idx,
                    saved_wpos=saved_wpos,
                )
                self._db.save_checkpoint(
                    job_id=job.job_id,
                    page_index=job.current_page_index,
                    stroke_index=job.resume_stroke_idx,
                    line_acked=job.resume_line_idx,
                    wpos=saved_wpos,
                )

            self._bus.publish(
                "job.event",
                {
                    "job_id": job.job_id,
                    "event": "paused",
                    "page_index": job.current_page_index,
                    "message": f"已安全暂停并抬笔（断点：第 {job.resume_stroke_idx} 笔）",
                    **self._pen_payload(job),
                },
            )
            self._publish_status()
            return {
                "job_state": JobState.PAUSED.value,
                "machine_state": MachineState.PAUSED.value,
            }

    def enter_pen_change(self, job_id: str | None = None) -> dict[str, Any]:
        if self.machine_state == MachineState.RUNNING:
            self.pause_job(job_id)

        with self._op_lock:
            with self._state_lock:
                job = self._require_job(job_id)
                if self._machine_state == MachineState.PEN_CHANGE:
                    return {
                        "job_state": JobState.PEN_CHANGE.value,
                        "machine_state": MachineState.PEN_CHANGE.value,
                    }
                if self._machine_state != MachineState.PAUSED:
                    raise MachineStateError(
                        f"Pen change requires PAUSED state (current: {self._machine_state.value})"
                    )
            return self._move_to_pen_change(job)

    def _move_to_pen_change(self, job: ActiveJobContext) -> dict[str, Any]:
        """Take a paused job to the pen-change position. The caller holds ``_op_lock``."""
        with self._state_lock:
            prof = self._profile

        pcx, pcy = self._parking_to_machine(prof.pen_change_pos_mm.x, prof.pen_change_pos_mm.y)
        cmds = manual_pen_up_commands(prof)
        cmds.append(f"G0 X{pcx:.3f} Y{pcy:.3f} F{int(round(prof.feed_travel))}")
        self._send_sync_lines(cmds, timeout=5.0)
        self._wait_grbl_idle(timeout=8.0)
        self._query_status_sync(timeout=0.5)

        with self._state_lock:
            if self._is_interrupted():
                return {
                    "job_state": self._job_state.value if self._job_state else JobState.ABORTED.value,
                    "machine_state": self._machine_state.value,
                }
            self._machine_state = MachineState.PEN_CHANGE
            self._job_state = JobState.PEN_CHANGE
            self._raise_attention("pen", _pen_call(self._pen_payload(job)))
            self._pen_state = "up"

        if self._db is not None:
            self._db.update_job(job.job_id, state=JobState.PEN_CHANGE.value)

        self._bus.publish(
            "job.event",
            {
                "job_id": job.job_id,
                "event": "pen_change_ready",
                "page_index": job.current_page_index,
                "message": (
                    f"已移至换笔位 ({prof.pen_change_pos_mm.x:.1f}, {prof.pen_change_pos_mm.y:.1f})，"
                    "请更换笔芯后点击继续"
                ),
                **self._pen_payload(job),
            },
        )
        self._publish_status()
        return {
            "job_state": JobState.PEN_CHANGE.value,
            "machine_state": MachineState.PEN_CHANGE.value,
        }

    def resume_job(self, job_id: str | None = None) -> dict[str, Any]:
        with self._op_lock:
            with self._state_lock:
                job = self._require_job(job_id)
                if self._machine_state not in (MachineState.PAUSED, MachineState.PEN_CHANGE):
                    raise MachineStateError(
                        f"Cannot resume job in state {self._machine_state.value}"
                    )
                next_pen = job.pen_at_breakpoint()
                pen_missing = (
                    self._machine_state == MachineState.PAUSED and next_pen != job.loaded_pen
                )
                prof = self._profile
                resume_line = job.resume_line_idx
                compiled = job.current_compiled
                bp_xy = compiled.stroke_start_xy.get(
                    job.resume_stroke_idx,
                    (job.saved_wpos["x"], job.saved_wpos["y"]),
                )

            if pen_missing:
                # Paused on the way to the pen-change position: the old pen is still in.
                return self._move_to_pen_change(job)

            prep_cmds = ["G21", "G90", "G17", "G94"]
            prep_cmds.extend(pen_up_commands(prof))
            prep_cmds.append(
                f"G0 X{bp_xy[0]:.3f} Y{bp_xy[1]:.3f} F{int(round(prof.feed_travel))}"
            )
            self._send_sync_lines(prep_cmds, timeout=5.0)
            self._wait_grbl_idle(timeout=8.0)

            with self._state_lock:
                if self._is_interrupted():
                    return {
                        "job_state": self._job_state.value if self._job_state else JobState.ABORTED.value,
                        "machine_state": self._machine_state.value,
                    }
                self._pause_event.clear()
                self._abort_event.clear()
                self._streamer.reset()
                job.loaded_pen = next_pen
                self._machine_state = MachineState.RUNNING
                self._job_state = JobState.STREAMING

            if self._db is not None:
                self._db.update_job(job.job_id, state=JobState.STREAMING.value)

            self._bus.publish(
                "job.event",
                {
                    "job_id": job.job_id,
                    "event": "resumed",
                    "page_index": job.current_page_index,
                    "message": f"从第 {job.resume_stroke_idx} 笔断点继续书写",
                    **self._pen_payload(job),
                },
            )
            self._publish_status()
            self._launch_job_stream_thread(start_line=resume_line)
            return {
                "job_state": JobState.STREAMING.value,
                "machine_state": MachineState.RUNNING.value,
            }

    def paper_ready(self, job_id: str | None, page_index: int) -> dict[str, Any]:
        with self._op_lock:
            with self._state_lock:
                job = self._require_job(job_id)
                if self._machine_state != MachineState.PAPER_CHANGE or self._job_state != JobState.WAIT_PAPER:
                    raise MachineStateError(
                        f"Machine is not waiting for paper change (state={self._machine_state.value})"
                    )
                if page_index in job.page_indices:
                    job.current_pos_in_list = job.page_indices.index(page_index)
                elif job.current_pos_in_list + 1 < len(job.page_indices):
                    job.current_pos_in_list += 1
                    page_index = job.current_page_index
                else:
                    raise ValueError(f"Invalid page_index {page_index} for job {job.job_id}")

                job.resume_line_idx = 0
                job.resume_stroke_idx = 0
                job.last_checkpoint_stroke = -1  # Counted per page.
                job.loaded_pen = job.pen_at_breakpoint()  # Asked for together with the paper.
                self._pause_event.clear()
                self._abort_event.clear()
                self._streamer.reset()
                self._machine_state = MachineState.RUNNING
                self._job_state = JobState.STREAMING

            if self._db is not None:
                self._db.update_job(
                    job.job_id,
                    state=JobState.STREAMING.value,
                    current_page_index=page_index,
                    last_stroke_index=0,
                    last_line_acked=0,
                )

            self._bus.publish(
                "job.event",
                {
                    "job_id": job.job_id,
                    "event": "started",
                    "page_index": page_index,
                    "message": f"换纸确认完成，开始书写第 {page_index + 1} 页",
                    **self._pen_payload(job),
                },
            )
            self._publish_status()
            self._launch_job_stream_thread(start_line=0)
            return {"job_state": JobState.STREAMING.value, "page_index": page_index}

    def abort_job(self, job_id: str | None = None) -> dict[str, Any]:
        with self._op_lock:
            with self._state_lock:
                job = self._require_job(job_id)
                if self._job_state is not None and self._job_state not in LIVE_JOB_STATES:
                    return {"job_state": self._job_state.value}
                was_running = self._machine_state in (
                    MachineState.RUNNING,
                    MachineState.HOLDING,
                    MachineState.FRAMING,
                )
                breakpoint_ = self._snapshot_breakpoint()
                self._abort_event.set()
                prof = self._profile

            with self._rx_cond:
                self._rx_cond.notify_all()

            if was_running:
                self._halt_motion(prof)
            elif self._worker_thread is not None and self._worker_thread.is_alive():
                self._worker_thread.join(timeout=2.0)

            if self._transport is not None and self._transport.is_open() and not self._estop_event.is_set():
                try:
                    ppx, ppy = self._parking_to_machine(
                        prof.paper_change_pos_mm.x, prof.paper_change_pos_mm.y
                    )
                    cmds = manual_pen_up_commands(prof)
                    cmds.append(f"G0 X{ppx:.3f} Y{ppy:.3f} F{int(round(prof.feed_travel))}")
                    self._send_sync_lines(cmds, timeout=4.0)
                    self._wait_grbl_idle(timeout=6.0)
                except Exception as exc:
                    logger.warning("Abort park move warning: %s", exc)

            with self._state_lock:
                self._job_state = JobState.ABORTED
                if (
                    not self._estop_event.is_set()
                    and self._machine_state
                    not in (
                        MachineState.DISCONNECTED,
                        MachineState.ESTOPPED,
                        MachineState.ERROR,
                    )
                ):
                    self._machine_state = MachineState.IDLE
                    # Left set, it would hide every later alarm until the next job.
                    self._abort_event.clear()
                self._pen_state = "up"
                page_idx = job.current_page_index

            self._save_breakpoint(breakpoint_)
            if self._db is not None:
                self._db.update_job(job.job_id, state=JobState.ABORTED.value)

            self._bus.publish(
                "job.event",
                {
                    "job_id": job.job_id,
                    "event": "aborted",
                    "page_index": page_idx,
                    "message": "任务已中止，笔尖已抬起并退回原位",
                },
            )
            self._publish_status()
            return {"job_state": JobState.ABORTED.value}

    def _is_interrupted(self) -> bool:
        """Whether an E-Stop, alarm or lost link ended the job during an operation on it."""
        return self._estop_event.is_set() or self._job_state not in LIVE_JOB_STATES

    def _require_job(self, job_id: str | None) -> ActiveJobContext:
        if self._job is None:
            raise MachineStateError("No active job")
        if job_id is not None and self._job.job_id != job_id:
            raise KeyError(f"Job {job_id} is not the active job ({self._job.job_id})")
        return self._job

    def _launch_job_stream_thread(self, *, start_line: int) -> None:
        if self._worker_thread is not None and self._worker_thread.is_alive():
            self._worker_thread.join(timeout=0.5)
        if self._job is not None:
            self._job.stream_start_line = start_line
        self._worker_thread = threading.Thread(
            target=self._run_job_page_worker,
            args=(start_line,),
            name="grbl-job-streamer",
            daemon=True,
        )
        self._worker_thread.start()

    def _run_job_page_worker(self, start_line: int) -> None:
        with self._state_lock:
            job = self._job
            if job is None:
                return
            compiled = job.current_compiled
            page_index = job.current_page_index
        run = next((r for r in compiled.pen_runs if r.end_line > start_line), None)
        next_run = compiled.run_after(run.first_stroke) if run is not None else None

        try:
            finished = self._stream_lines(
                compiled.lines[: run.end_line] if run is not None and next_run else compiled.lines,
                is_job=True,
                start_line=start_line,
                compiled=compiled,
                job=job,
            )
            if not finished:
                return

            if not self._wait_motion_done(is_job=True):
                return

            if run is not None and next_run is not None:
                self._publish_job_progress(job, compiled, run.end_line - 1)
                self._wait_for_next_pen(job, compiled, next_run)
                return

            self._publish_job_progress(job, compiled, len(compiled.lines) - 1, force=True)
            with self._state_lock:
                wpos_snap = {
                    "x": round(self._wpos.x, 3),
                    "y": round(self._wpos.y, 3),
                    "z": round(self._wpos.z, 3),
                }
            if self._db is not None:
                self._db.save_checkpoint(
                    job_id=job.job_id,
                    page_index=page_index,
                    stroke_index=len(compiled.stroke_to_line),
                    line_acked=len(compiled.lines),
                    wpos=wpos_snap,
                )

            self._bus.publish(
                "job.event",
                {
                    "job_id": job.job_id,
                    "event": "page_done",
                    "page_index": page_index,
                    "message": f"第 {page_index + 1} 页书写完成",
                },
            )

            following = self._following_document(job)
            with self._state_lock:
                if self._stream_interrupted(is_job=True):
                    return
                next_page = job.next_page_index
                if next_page is not None:
                    self._machine_state = MachineState.PAPER_CHANGE
                    self._job_state = JobState.WAIT_PAPER
                    # One call for both: the paper prompt also confirms the pen.
                    needed = self._pen_payload(job)
                    also = f"，并换上「{needed['pen']['name']}」笔" if needed["pen_change"] else ""
                    sheet = sheet_change(job.page_indices, next_page) if job.duplex else None
                    self._raise_attention(*_paper_call(page_index, next_page, sheet, also))
                    self._pen_state = "up"
                else:
                    self._machine_state = MachineState.IDLE
                    self._job_state = JobState.COMPLETED
                    self._raise_attention(
                        "done",
                        f"这份已写完，请换纸，队列里下一份是「{following}」" if following else "全部页面已写完",
                    )
                    self._pen_state = "up"

            if next_page is not None:
                if self._db is not None:
                    self._db.update_job(
                        job.job_id,
                        state=JobState.WAIT_PAPER.value,
                        current_page_index=next_page,
                    )
                pen_payload = self._pen_payload(job)
                pen_note = (
                    f"，并换上「{pen_payload['pen']['name']}」笔" if pen_payload["pen_change"] else ""
                )
                if sheet is not None and sheet["flip"]:
                    message = f"正面全部写完，请把整叠纸翻面放回{pen_note}，确认后写背面第 {next_page + 1} 页"
                elif sheet is not None and sheet["side"] == "back":
                    message = (
                        f"第 {page_index + 1} 页已完成，请放上第 {sheet['sheet_page_index'] + 1} 页那张纸，"
                        f"空白面朝上{pen_note}，确认后写背面第 {next_page + 1} 页"
                    )
                else:
                    message = f"第 {page_index + 1} 页已完成，请更换新纸{pen_note}后确认继续第 {next_page + 1} 页"
                self._bus.publish(
                    "job.event",
                    {
                        "job_id": job.job_id,
                        "event": "paper_change_required",
                        "page_index": next_page,
                        "completed_page_index": page_index,
                        "sheet": sheet,
                        "message": message,
                        **pen_payload,
                    },
                )
            else:
                if self._db is not None:
                    self._db.update_job(job.job_id, state=JobState.COMPLETED.value)
                self._bus.publish(
                    "job.event",
                    {
                        "job_id": job.job_id,
                        "event": "job_done",
                        "page_index": page_index,
                        "message": "全部页面书写完成",
                        "next_in_queue": following,
                    },
                )
                # Asleep, the motors let go and the zero point is lost for the next document.
                if self._profile.sleep_after_job and following is None:
                    self._enter_sleep()
            self._publish_status()

        except Exception as exc:
            if self._estop_event.is_set() or self._abort_event.is_set():
                return  # Whoever stopped the job reports its end.
            logger.exception("Job streaming worker failed: %s", exc)
            self._save_breakpoint(self._snapshot_breakpoint())
            with self._state_lock:
                self._job_state = JobState.FAILED
                if self._machine_state == MachineState.RUNNING and not self._estop_event.is_set():
                    self._raise_attention("fault", f"书写中断：{exc}")
                    self._machine_state = MachineState.ALARM
            if self._db is not None:
                self._db.update_job(
                    job.job_id, state=JobState.FAILED.value, error_message=str(exc)
                )
            self._bus.publish(
                "job.event",
                {
                    "job_id": job.job_id,
                    "event": "failed",
                    "page_index": page_index,
                    "message": f"任务执行异常: {exc}",
                },
            )
            self._publish_status()

    def zeroes_on_start(self, profile: MachineProfile, *, keep_zero: bool) -> bool:
        """Whether a new job takes the place of the pen as its zero point."""
        with self._state_lock:
            return (
                profile.auto_zero_on_start
                and self._alignment is None
                and not (keep_zero and self._work_zero == "set")
            )

    def _following_document(self, job: ActiveJobContext) -> str | None:
        if job.next_page_index is not None:
            return None
        try:
            return self.next_in_queue(job.job_id)
        except Exception as exc:  # The page is written; a queue that cannot be read must not fail it.
            logger.warning("Could not read the writing queue: %s", exc)
            return None

    def _publish_job_progress(
        self,
        job: ActiveJobContext,
        compiled: CompiledGcode,
        acked_line: int,
        *,
        force: bool = False,
    ) -> None:
        line_total = max(1, len(compiled.lines))
        clamped_line = max(0, min(acked_line, line_total - 1))
        stroke_total = max(1, len(compiled.stroke_to_line))
        s_idx = (
            compiled.line_to_stroke[clamped_line]
            if clamped_line < len(compiled.line_to_stroke)
            else -1
        )
        if s_idx < 0:
            s_idx = stroke_total if force else job.resume_stroke_idx
        else:
            job.resume_stroke_idx = s_idx

        pct = 100.0 if force else round(min(99.9, (clamped_line + 1) / line_total * 100.0), 2)
        elapsed_s = round(time.monotonic() - job.started_at, 2)
        eta_s = round(max(0.0, compiled.est_s * (1.0 - pct / 100.0)), 2)

        with self._state_lock:
            pgx, pgy = self._machine_to_page(self._wpos.x, self._wpos.y)
            pen_xy = {"x": round(pgx, 2), "y": round(pgy, 2)}
            wpos_snap = {
                "x": round(self._wpos.x, 3),
                "y": round(self._wpos.y, 3),
                "z": round(self._wpos.z, 3),
            }
            jstate = self._job_state.value if self._job_state else JobState.STREAMING.value

        payload = {
            "job_id": job.job_id,
            "job_state": jstate,
            "page_index": job.current_page_index,
            "page_count": len(job.page_indices),
            "duplex": job.duplex,
            "stroke_index": s_idx,
            "stroke_total": stroke_total,
            "seg_index": clamped_line + 1,
            "seg_total": line_total,
            "line_acked": clamped_line + 1,
            "line_total": line_total,
            "pct": pct,
            "pen_xy": pen_xy,
            "elapsed_s": elapsed_s,
            "eta_s": eta_s,
            "draw_mm": compiled.draw_mm,
            "travel_mm": compiled.travel_mm,
        }
        job.last_progress = payload
        self._bus.publish("job.progress", payload)

        if self._db is None:
            return
        # The acknowledged line runs ahead of the pen by a full planner; a breakpoint taken from it
        # would skip every queued stroke after a power loss.
        stroke, line = s_idx, clamped_line + 1
        if not force:
            if acked_line < job.stream_start_line:
                return
            stroke, line = locate_resume_point(
                compiled,
                clamped_line,
                (wpos_snap["x"], wpos_snap["y"]),
                start_line=job.stream_start_line,
                planner_blocks=self._planner_capacity,
            )
        now = time.monotonic()
        advanced = stroke - job.last_checkpoint_stroke
        if (
            force
            or advanced >= _CHECKPOINT_STROKES
            or (advanced > 0 and now - job.last_checkpoint_at >= _CHECKPOINT_INTERVAL_S)
        ):
            job.last_checkpoint_stroke = stroke
            job.last_checkpoint_at = now
            self._db.save_checkpoint(
                job_id=job.job_id,
                page_index=job.current_page_index,
                stroke_index=stroke,
                line_acked=line,
                wpos=wpos_snap,
            )
            self._db.update_job(job.job_id, progress=payload)
