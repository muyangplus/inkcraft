"""Shared state, error, and job context types for MachineController."""

from __future__ import annotations

from dataclasses import dataclass, field
import time
from typing import Any, Literal
import uuid

from inkcraft.api.schemas import JobState, MachineProfile, MachineState, Vec3
from inkcraft.gcode.compiler import CompiledGcode


class MachineStateError(RuntimeError):
    """Raised when an operation is disallowed in the current MachineState/JobState."""


@dataclass
class ActiveJobContext:
    """In-memory runtime state for the currently executing multi-page writing job."""

    job_id: str
    layout_id: str
    profile_id: str
    compiled_pages: dict[int, CompiledGcode]
    page_indices: list[int]
    duplex: bool = False
    current_pos_in_list: int = 0
    started_at: float = field(default_factory=time.monotonic)
    resume_line_idx: int = 0
    resume_stroke_idx: int = 0
    stream_start_line: int = 0
    saved_wpos: dict[str, float] = field(default_factory=lambda: {"x": 0.0, "y": 0.0, "z": 0.0})
    last_checkpoint_stroke: int = -1
    last_checkpoint_at: float = 0.0
    last_progress: dict[str, Any] = field(default_factory=dict)
    aligned: bool = False
    pens: list[dict[str, Any]] = field(default_factory=list)  # empty: written with a single pen
    selection: list[int] | None = None  # strokes of the only page; None: all of them
    loaded_pen: int | None = None  # what the operator last confirmed to have put in

    def pen_at_breakpoint(self) -> int | None:
        """Pen that draws the stroke the job continues with."""
        run = self.current_compiled.run_at(self.resume_stroke_idx)
        return run.pen if run is not None else self.loaded_pen

    def pen_of_next_page(self) -> int | None:
        """Pen that draws the first stroke after the coming paper change."""
        pos = self.current_pos_in_list + 1
        if pos >= len(self.page_indices):
            return self.loaded_pen
        run = self.compiled_pages[self.page_indices[pos]].run_at(0)
        return run.pen if run is not None else self.loaded_pen

    @property
    def current_page_index(self) -> int:
        return self.page_indices[self.current_pos_in_list]

    @property
    def next_page_index(self) -> int | None:
        pos = self.current_pos_in_list + 1
        return self.page_indices[pos] if pos < len(self.page_indices) else None

    @property
    def current_compiled(self) -> CompiledGcode:
        return self.compiled_pages[self.current_page_index]


_ActiveJob = ActiveJobContext

# GRBL greets again after a reset. A greeting this soon after one we caused or were told about is its
# answer; at any other time the control board has restarted by itself.
RESET_ANSWER_S = 3.0

LIVE_JOB_STATES = frozenset(
    {
        JobState.QUEUED,
        JobState.PREPARING,
        JobState.STREAMING,
        JobState.PAUSED,
        JobState.PEN_CHANGE,
        JobState.WAIT_PAPER,
    }
)


AttentionKind = Literal["paper", "flip", "pen", "done", "fault"]


@dataclass(frozen=True)
class Attention:
    """Something the operator should be called for. ``attention_id`` is unique per occurrence."""

    kind: AttentionKind
    message: str
    attention_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    raised_at: float = field(default_factory=time.monotonic)


@dataclass(frozen=True)
class BreakpointSnapshot:
    """What is known about a running stream at the instant it gets interrupted."""

    job_id: str
    page_index: int
    compiled: CompiledGcode
    start_line: int
    acked_line: int
    wpos: dict[str, float]
    planner_blocks: int

__all__ = [
    "ActiveJobContext",
    "Attention",
    "AttentionKind",
    "BreakpointSnapshot",
    "LIVE_JOB_STATES",
    "_ActiveJob",
    "JobState",
    "MachineProfile",
    "MachineState",
    "MachineStateError",
    "Vec3",
]
