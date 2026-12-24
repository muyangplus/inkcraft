"""Pens of a multi-colour layout and the runs of strokes each of them draws."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Iterable

from inkcraft.machine.geometry import page_delta_to_machine

if TYPE_CHECKING:  # avoid import cycle: api -> gcode -> api
    from inkcraft.api.schemas import MachineProfile


@dataclass(frozen=True)
class PenRun:
    """Consecutive strokes of a compiled page that one pen draws."""

    pen: int
    first_stroke: int
    end_line: int  # exclusive; includes the move to the pen-change position


def group_runs(pens: Iterable[int]) -> list[tuple[int, int]]:
    """``[0, 0, 2]`` -> ``[(0, 2), (2, 1)]``: pen index and number of consecutive strokes."""
    runs: list[tuple[int, int]] = []
    for pen in pens:
        if runs and runs[-1][0] == pen:
            runs[-1] = (pen, runs[-1][1] + 1)
        else:
            runs.append((pen, 1))
    return runs


def layout_pens(config: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Pens of a stored layout configuration; empty when it is written with a single pen."""
    ink = (config or {}).get("ink") or {}
    if not ink.get("enabled"):
        return []
    return [
        {"index": i, "pen_id": p["pen_id"], "name": p["name"].strip() or f"笔 {i + 1}", "color": p["color"]}
        for i, p in enumerate(ink.get("pens") or [])
    ]


def pen_info(pens: list[dict[str, Any]], index: int) -> dict[str, Any] | None:
    return dict(pens[index]) if 0 <= index < len(pens) else None


def nib_shifts(
    profile: MachineProfile, pens: list[dict[str, Any]], zero_pen_id: str | None
) -> dict[int, tuple[float, float]]:
    """Machine movement that brings each pen (by index) to where the pen that set the zero writes.

    The offsets are read off the paper, so they follow the axes and mirrors of the machine, but not
    the rotation of a drawing. Pens that need no shift are left out.
    """
    stored = profile.pen_offsets_mm

    def offset(pen_id: str | None) -> tuple[float, float]:
        found = stored.get(pen_id) if pen_id is not None else None
        return (found.x, found.y) if found is not None else (0.0, 0.0)

    zero_x, zero_y = offset(zero_pen_id)
    shifts: dict[int, tuple[float, float]] = {}
    for pen in pens:
        x, y = offset(pen["pen_id"])
        shift = page_delta_to_machine(zero_x - x, zero_y - y, profile)
        if max(abs(shift[0]), abs(shift[1])) >= 1e-3:
            shifts[pen["index"]] = shift
    return shifts
