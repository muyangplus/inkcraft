"""Several layouts written one after another, with a paper change in between.

Each item is written by a job of its own, which the operator starts after changing the paper. So
breakpoints, history and recovery need nothing special, and how far an item got is read from its job.
"""

from __future__ import annotations

from typing import Any, Literal

from inkcraft.core.db import Database

QueueStatus = Literal["waiting", "active", "done", "stopped"]


def list_queue(db: Database, active_job_id: str | None) -> list[dict[str, Any]]:
    """Queue items in writing order with their ``status``. ``active_job_id`` is the job in progress."""
    return [{**item, "status": _status(item, active_job_id)} for item in db.list_queue()]


def _status(item: dict[str, Any], active_job_id: str | None) -> QueueStatus:
    if item["job_id"] is None:
        return "waiting"
    if item["job_id"] == active_job_id:
        return "active"
    # Neither running nor completed: aborted, failed, or cut short with the program.
    return "done" if item["job_state"] == "COMPLETED" else "stopped"


def next_after(db: Database, job_id: str) -> str | None:
    """Name of the item to write after ``job_id``; None for the last one and for jobs outside the queue."""
    items = db.list_queue()
    if all(item["job_id"] != job_id for item in items):
        return None
    following = next((item for item in items if item["job_id"] is None), None)
    return None if following is None else following["document_name"] or "未命名文稿"
