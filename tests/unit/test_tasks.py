"""Background tasks: giving one up, and what is left of them after a restart."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
import threading
import time

import pytest

from inkcraft.core.db import Database
from inkcraft.core.events import EventBus
from inkcraft.core.tasks import TaskManager


@pytest.fixture
def db(tmp_path: Path) -> Iterator[Database]:
    database = Database(tmp_path / "app.db")
    yield database
    database.close()


def _finished(tasks: TaskManager, task_id: str) -> dict:
    deadline = time.monotonic() + 10
    while (task := tasks.get_task(task_id))["state"] not in ("done", "failed"):
        assert time.monotonic() < deadline
        time.sleep(0.01)
    return task


def test_a_layout_is_given_up_at_its_next_report(db: Database) -> None:
    tasks = TaskManager(db, EventBus(), max_workers=1)
    started, go_on, went_past = threading.Event(), threading.Event(), threading.Event()

    def compose(_task_id: str, report) -> None:
        started.set()
        go_on.wait(10)
        report("compose", 50.0, "", None, None)
        went_past.set()

    running = tasks.submit("compose", compose)
    waiting = tasks.submit("compose", lambda _id, _report: went_past.set())
    assert started.wait(10)
    tasks.cancel(running)
    tasks.cancel(waiting)
    go_on.set()
    for task_id in (running, waiting):
        assert _finished(tasks, task_id)["stage"] == "cancelled"
    assert not went_past.is_set()

    done = tasks.submit("compose", lambda _id, _report: {"layout_id": "ly_1"})
    assert _finished(tasks, done)["state"] == "done"
    tasks.cancel(done)
    assert tasks.get_task(done)["result"] == {"layout_id": "ly_1"}
    tasks.shutdown()


def test_other_work_is_not_left_half_done(db: Database) -> None:
    tasks = TaskManager(db, EventBus(), max_workers=1)
    go_on = threading.Event()
    task_id = tasks.submit("font_import", lambda _id, _report: go_on.wait(10) and None)
    with pytest.raises(ValueError, match="不能取消"):
        tasks.cancel(task_id)
    go_on.set()
    assert _finished(tasks, task_id)["state"] == "done"
    tasks.shutdown()


def test_tasks_cut_off_by_an_exit_are_reported_as_failed(db: Database) -> None:
    tasks = TaskManager(db, EventBus())
    cut_off = tasks.create_task("parse")
    old = tasks.submit("compose", lambda _id, _report: None)
    _finished(tasks, old)
    tasks.shutdown()
    db._conn.execute("UPDATE tasks SET updated_at = '2020-01-01T00:00:00Z' WHERE task_id = ?", (old,))

    db.upsert_document(doc_id="cut_off", filename="a.pdf", file_type="pdf", sha256="")
    db.upsert_document(doc_id="finished", filename="b.pdf", file_type="pdf", sha256="", status="ready")

    db.close_old_tasks()
    assert {d["doc_id"]: d["status"] for d in db.list_documents()} == {"cut_off": "failed", "finished": "ready"}
    restarted = TaskManager(db, EventBus())
    assert restarted.get_task(cut_off)["state"] == "failed"
    assert restarted.get_task(old) is None
    restarted.shutdown()
