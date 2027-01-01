"""Alignment of the sheet on the machine, kept in memory for as long as its work zero holds."""

from __future__ import annotations

from typing import Any
import uuid

from inkcraft.gcode.compiler import manual_pen_up_commands, split_custom_gcode
from inkcraft.grbl.controller_calibration import changes_coordinates
from inkcraft.grbl.controller_types import (
    LIVE_JOB_STATES,
    MachineProfile,
    MachineState,
    MachineStateError,
)
from inkcraft.machine.alignment import (
    AlignmentError,
    AlignmentMark,
    PaperAlignment,
    check_marks,
    solve_alignment,
)

# Settings of a profile that decide where a page point lands on the machine.
_GEOMETRY_FIELDS = (
    "origin", "x_axis", "y_axis", "swap_xy", "invert_x", "invert_y", "offset_mm", "rotation_deg",
)


class _ControllerAlignmentMixin:
    """``_base_profile`` is the stored profile, ``_profile`` the same with the sheet's alignment.

    Marks and alignment are machine coordinates, so they only exist while the work zero they were
    measured with does: ``_set_work_zero`` is the one place that drops them.
    """

    @property
    def base_profile(self) -> MachineProfile:
        """The active profile as stored, without the alignment of the current sheet."""
        with self._state_lock:
            return self._base_profile

    def page_mapping(self) -> tuple[MachineProfile, PaperAlignment | None]:
        """What to compile a page with; ``start_job`` checks that it still holds."""
        with self._state_lock:
            return self._base_profile, self._alignment

    def _adopt_profile(self, profile: MachineProfile) -> bool:
        """Make ``profile`` the active one. Returns whether pages land elsewhere because of it."""
        with self._state_lock:
            before = self._base_profile
            self._base_profile = profile
            self._apply_alignment()
            return any(getattr(before, f) != getattr(profile, f) for f in _GEOMETRY_FIELDS)

    def _apply_alignment(self) -> None:
        base, alignment = self._base_profile, self._alignment
        self._profile = alignment.applied_to(base) if alignment is not None else base

    # ------------------------------------------------------------------
    # Marks
    # ------------------------------------------------------------------

    def record_alignment_mark(
        self, index: int, page: tuple[float, float], page_w: float, page_h: float
    ) -> dict[str, Any]:
        """The pen stands on ``page``: remember its machine position, then lift it."""
        if index not in (0, 1):
            raise ValueError("只有两个对位点")
        with self._op_lock:
            self._require_alignment_ready()
            with self._state_lock:
                other = self._marks.get(1 - index) if self._marks_page == (page_w, page_h) else None
            check_marks(page_w, page_h, [page] if other is None else [page, other.page])
            if not self._wait_grbl_idle(timeout=3.0):
                raise MachineStateError("写字机还没有停稳，请稍后再记录")
            with self._state_lock:
                self._require_alignment_ready()
                mark = AlignmentMark(page=page, machine=(self._wpos.x, self._wpos.y))
                self._marks = {index: mark} if other is None else {index: mark, 1 - index: other}
                self._marks_page = (page_w, page_h)
            self._send_sync_lines(manual_pen_up_commands(self.base_profile), timeout=2.0)
            self._wait_grbl_idle(timeout=2.0)
        self._publish_status()
        return self.alignment_snapshot()

    def _require_alignment_ready(self) -> None:
        with self._state_lock:
            if self._machine_state != MachineState.IDLE:
                raise MachineStateError(f"对位需要写字机空闲（当前 {self._machine_state.value}）")
            self._require_fresh_zero()
            if self._work_zero != "set":
                raise MachineStateError("请先把笔尖移到纸角并「设为 0 点」，再开始对位")

    def _solve_marks(self) -> PaperAlignment | None:
        """What the two marks give; None while one is missing. Raises ``AlignmentError``."""
        with self._state_lock:
            if len(self._marks) < 2 or self._marks_page is None:
                return None
            page_w, page_h = self._marks_page
            return solve_alignment(
                uuid.uuid4().hex[:8], self._base_profile, page_w, page_h, (self._marks[0], self._marks[1])
            )

    # ------------------------------------------------------------------
    # The alignment in force
    # ------------------------------------------------------------------

    def confirm_alignment(self) -> dict[str, Any]:
        """Use the solution of the two marks for everything that maps page to machine."""
        with self._op_lock, self._state_lock:
            self._require_alignment_ready()
            alignment = self._solve_marks()
            if alignment is None:
                raise MachineStateError("还没有记录两个对位点")
            self._require_no_offset_gcode(self._base_profile)
            self._alignment = alignment
            self._apply_alignment()
            self._zero_pen_id = None  # Placement now goes by the pen the marks were touched with.
            self._marks = {}
            self._marks_page = None
        self._publish_status()
        return self.alignment_snapshot()

    def clear_alignment(self) -> dict[str, Any]:
        """Forget marks and alignment because the operator asked for it."""
        with self._op_lock:
            self._forbid_with_aligned_job("清除对位")
            with self._state_lock:
                self._drop_alignment()
                self._zero_pen_id = None
        self._publish_status()
        return self.alignment_snapshot()

    def _drop_alignment(self) -> tuple[bool, bool]:
        """Returns whether there was an alignment, and whether there were marks."""
        had = (self._alignment is not None, bool(self._marks))
        self._alignment = None
        self._marks = {}
        self._marks_page = None
        self._apply_alignment()
        return had

    def _invalidate_alignment(self, reason: str) -> None:
        """Drop everything measured with a work zero that no longer holds, and say so."""
        with self._state_lock:
            aligned, marked = self._drop_alignment()
        if not (aligned or marked):
            return
        what = "纸张对位已失效" if aligned else "已记录的对位点已失效"
        self._bus.publish(
            "alarm",
            {"code": "ALIGNMENT_CLEARED", "message": f"{what}：{reason}。需要时请重新对位", "severity": "warn"},
        )

    def _forbid_with_aligned_job(self, action: str) -> None:
        """The rest of a live job is already compiled for the alignment it was started with."""
        with self._state_lock:
            if self._job is not None and self._job.aligned and self._job_state in LIVE_JOB_STATES:
                raise MachineStateError(f"本次作业使用了纸张对位，写完或中止前不能{action}")

    def _require_no_offset_gcode(self, profile: MachineProfile) -> None:
        for line in split_custom_gcode(profile.start_gcode) + split_custom_gcode(profile.end_gcode):
            if changes_coordinates(line):
                raise AlignmentError(
                    f"机台档案的自定义起止代码会改变 0 点或步数（{line}），不能和纸张对位一起使用"
                )

    def alignment_snapshot(self) -> dict[str, Any]:
        with self._state_lock:
            result: PaperAlignment | None = None
            error: str | None = None
            try:
                result = self._solve_marks()
            except AlignmentError as exc:
                error = str(exc)
            page = self._marks_page
            return {
                "marks": [
                    {
                        "index": i,
                        "page": {"x": m.page[0], "y": m.page[1]},
                        "machine": {"x": round(m.machine[0], 3), "y": round(m.machine[1], 3)},
                    }
                    for i, m in sorted(self._marks.items())
                ],
                "page_mm": {"x": page[0], "y": page[1]} if page is not None else None,
                "result": _describe(result),
                "error": error,
                "active": _describe(self._alignment),
            }


def _describe(alignment: PaperAlignment | None) -> dict[str, Any] | None:
    if alignment is None:
        return None
    return {
        "page_mm": {"x": alignment.page_w, "y": alignment.page_h},
        "offset_mm": {"x": round(alignment.offset[0], 3), "y": round(alignment.offset[1], 3)},
        "rotation_deg": round(alignment.rotation_deg, 3),
        "turned_deg": round(alignment.turned_deg, 3),
        "page_distance_mm": round(alignment.page_distance_mm, 2),
        "measured_distance_mm": round(alignment.measured_distance_mm, 2),
        "residual_mm": round(alignment.residual_mm, 2),
        "needs_size_calibration": alignment.needs_size_calibration,
    }


__all__ = ["_ControllerAlignmentMixin"]
