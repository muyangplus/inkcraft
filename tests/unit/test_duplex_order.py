"""Duplex order must match what the operator finds when following the paper instructions."""

from __future__ import annotations

from pathlib import Path
import sqlite3

import pytest

from inkcraft.core.db import Database
from inkcraft.grbl.duplex import duplex_order, is_back, sheet_change


@pytest.mark.parametrize(
    ("pages", "order"),
    [
        ([0, 1, 2, 3], [0, 2, 1, 3]),
        ([0, 1, 2, 3, 4], [0, 2, 4, 1, 3]),
        ([1, 2, 3, 4], [2, 4, 1, 3]),
        ([0, 1], [0, 1]),
        ([1, 2], [2, 1]),
        ([0], [0]),
    ],
)
def test_fronts_come_first_then_backs(pages: list[int], order: list[int]) -> None:
    assert duplex_order(pages) == order


@pytest.mark.parametrize("start", [0, 1, 2, 3])
@pytest.mark.parametrize("end", [2, 3, 4, 5, 8])
def test_instructions_find_every_sheet_in_a_simulated_stack(start: int, end: int) -> None:
    """Handle paper exactly as told and check that each back lands behind its own front."""
    pages = duplex_order(list(range(start, end + 1)))
    stack: list[int] = []  # Finished fronts, top last, face up.
    turned = False
    for prev, page in zip(pages, pages[1:]):
        info = sheet_change(pages, page)
        if not is_back(prev):
            stack.append(prev)
        assert info["flip"] == (is_back(page) and not turned)
        if info["flip"]:
            stack.reverse()
            turned = True
            assert info["blank_backs"] == ([end] if not is_back(end) else [])
        if is_back(page):
            assert info["sheet_page_index"] == page - 1
            if info["on_top"]:
                assert stack.pop() == page - 1
            else:
                assert page - 1 not in stack  # Its front belongs to an earlier job.
        else:
            assert (info["side"], info["on_top"]) == ("front", False)
    # Only the last sheet of an odd page count stays, and it was never in the way.
    assert stack == ([end] if turned and not is_back(end) else stack)


def test_only_a_leading_back_page_is_not_on_the_stack() -> None:
    order = duplex_order([1, 2, 3, 4, 5])
    assert [sheet_change(order, p)["on_top"] for p in (1, 3, 5)] == [False, True, True]


def test_older_databases_gain_the_duplex_column(tmp_path: Path) -> None:
    path = tmp_path / "app.db"
    Database(path).close()
    with sqlite3.connect(path) as conn:
        conn.execute("ALTER TABLE jobs DROP COLUMN duplex")
        conn.execute(
            "INSERT INTO jobs (job_id, layout_id, profile_id, state, page_indices_json, created_at, updated_at)"
            " VALUES ('old', 'ly', 'p', 'ABORTED', '[0, 1]', '', '')"
        )
    for _ in range(2):  # Opening again must not try to add it twice.
        db = Database(path)
        row = db.get_job("old")
        assert row is not None and row["duplex"] is False
        db.close()
