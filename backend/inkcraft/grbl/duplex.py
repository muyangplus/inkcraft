"""Page order and paper handling for writing both sides of loose sheets.

The machine holds one sheet at a time. All fronts (odd page numbers) are written first, each finished
sheet going face up onto the previous one, so the last front ends up on top. Turning the whole stack
over reverses it: the first sheet is on top again, blank side up. Taking sheets from the top therefore
needs the backs in ascending order. This also leaves the last sheet of an odd page count, which has no
back, at the bottom, where nobody has to pick it out.

Page indices are 0-based, so fronts have even indices and the back of page ``i`` is ``i + 1``.
"""

from __future__ import annotations

from typing import Any


def is_back(page_index: int) -> bool:
    return page_index % 2 == 1


def duplex_order(page_indices: list[int]) -> list[int]:
    """All fronts, then all backs, both ascending."""
    return sorted(set(page_indices), key=lambda p: (is_back(p), p))


def sheet_change(page_indices: list[int], next_page: int) -> dict[str, Any]:
    """Describe the sheet to load before ``next_page`` of a job written in ``duplex_order``."""
    pos = page_indices.index(next_page)
    if not is_back(next_page):
        return {"side": "front", "flip": False, "sheet_page_index": None, "on_top": False, "blank_backs": []}

    fronts = [p for p in page_indices if not is_back(p)]
    sheets_taken = {p - 1 for p in page_indices[:pos] if is_back(p)}
    stack = [p for p in fronts if p not in sheets_taken]  # From the top, once turned over.
    flip = pos > 0 and not is_back(page_indices[pos - 1])
    return {
        "side": "back",
        "flip": flip,
        # The sheet is known by the page already written on its front.
        "sheet_page_index": next_page - 1,
        # False when that front was written by an earlier job, so its place in the stack is unknown.
        "on_top": bool(stack) and stack[0] == next_page - 1,
        "blank_backs": [p for p in fronts if p + 1 not in page_indices] if flip else [],
    }
