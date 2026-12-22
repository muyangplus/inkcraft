"""Pens of a multi-colour layout and the runs of strokes each of them draws."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable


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
