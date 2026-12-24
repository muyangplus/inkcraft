"""Background TaskManager for parse, compose, and font_import tasks."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import logging
import threading
from typing import Any, Callable
import uuid

from inkcraft.api.schemas import TaskKind, TaskState
from inkcraft.core.db import Database
from inkcraft.core.events import EventBus

logger = logging.getLogger(__name__)

ProgressReporter = Callable[[str, float, str, int | None, int | None], None]


# Making a layout changes nothing else, so it can be dropped at any point.
CANCELLABLE_KINDS: frozenset[TaskKind] = frozenset({"compose"})


class TaskCancelled(Exception):
    """Raised by the progress report of a task that nobody waits for any more."""


class TaskManager:
    """Runs background tasks in a worker pool and streams task.progress events."""

    def __init__(
        self,
        db: Database,
        event_bus: EventBus,
        *,
        max_workers: int = 4,
    ) -> None:
        self._db = db
        self._bus = event_bus
        self._pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="hw-task")
        self._lock = threading.RLock()
        self._tasks: dict[str, dict[str, Any]] = {}  # unfinished ones; the database keeps the rest
        self._cancelled: set[str] = set()

    def create_task(
        self,
        kind: TaskKind,
        *,
        stage: str = "queued",
        message: str = "",
        task_id: str | None = None,
    ) -> str:
        tid = task_id or f"tsk_{uuid.uuid4().hex[:10]}"
        record: dict[str, Any] = {
            "task_id": tid,
            "kind": kind,
            "state": "pending",
            "stage": stage,
            "pct": 0.0,
            "page": None,
            "page_count": None,
            "message": message,
            "result": None,
            "error": None,
        }
        with self._lock:
            self._tasks[tid] = record
        self._db.upsert_task(record)
        self._publish(record)
        return tid

    def update_task(
        self,
        task_id: str,
        *,
        state: TaskState | None = None,
        stage: str | None = None,
        pct: float | None = None,
        page: int | None = None,
        page_count: int | None = None,
        message: str | None = None,
        result: dict[str, Any] | None = None,
        error: str | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            record = self._tasks.get(task_id)
            if record is None:
                loaded = self._db.get_task(task_id)
                if loaded is None:
                    raise KeyError(f"Task not found: {task_id}")
                record = loaded
                self._tasks[task_id] = record
            if state is not None:
                record["state"] = state
            if stage is not None:
                record["stage"] = stage
            if pct is not None:
                record["pct"] = round(max(0.0, min(100.0, float(pct))), 2)
            if page is not None:
                record["page"] = int(page)
            if page_count is not None:
                record["page_count"] = int(page_count)
            if message is not None:
                record["message"] = message
            if result is not None:
                record["result"] = result
            if error is not None:
                record["error"] = error
            snapshot = dict(record)

        self._db.upsert_task(snapshot)
        self._publish(snapshot)
        return snapshot

    def submit(
        self,
        kind: TaskKind,
        fn: Callable[[str, ProgressReporter], dict[str, Any] | None],
        *,
        initial_stage: str = "queued",
        initial_message: str = "",
        task_id: str | None = None,
    ) -> str:
        tid = self.create_task(
            kind, stage=initial_stage, message=initial_message, task_id=task_id
        )

        def _report(
            stage: str,
            pct: float,
            message: str = "",
            page: int | None = None,
            page_count: int | None = None,
        ) -> None:
            self._raise_if_cancelled(tid)
            self.update_task(
                tid,
                state="running",
                stage=stage,
                pct=pct,
                page=page,
                page_count=page_count,
                message=message,
            )

        def _runner() -> None:
            try:
                self._raise_if_cancelled(tid)
                self.update_task(tid, state="running", stage="starting", pct=1.0)
                result = fn(tid, _report)
                self.update_task(
                    tid,
                    state="done",
                    stage="done",
                    pct=100.0,
                    message="完成",
                    result=result if isinstance(result, dict) else None,
                )
            except TaskCancelled:
                self.update_task(tid, state="failed", stage="cancelled", message="已取消", error="已取消")
            except Exception as exc:
                logger.exception("Background task %s (%s) failed: %s", tid, kind, exc)
                self.update_task(
                    tid,
                    state="failed",
                    stage="failed",
                    message=str(exc),
                    error=str(exc),
                )
            finally:
                with self._lock:
                    self._tasks.pop(tid, None)
                    self._cancelled.discard(tid)

        self._pool.submit(_runner)
        return tid

    def cancel(self, task_id: str) -> None:
        """Stop a task at its next progress report. Finished tasks stay as they are.

        Raises ``ValueError`` for work that must not be left half done.
        """
        with self._lock:
            record = self._tasks.get(task_id)
            if record is None:
                return
            if record["kind"] not in CANCELLABLE_KINDS:
                raise ValueError("这类任务开始后不能取消")
            self._cancelled.add(task_id)

    def _raise_if_cancelled(self, task_id: str) -> None:
        with self._lock:
            if task_id in self._cancelled:
                raise TaskCancelled(task_id)

    def has_running(self) -> bool:
        with self._lock:
            return any(t["state"] in ("pending", "running") for t in self._tasks.values())

    def get_task(self, task_id: str) -> dict[str, Any] | None:
        with self._lock:
            rec = self._tasks.get(task_id)
            if rec is not None:
                return self._format_task(rec)
        return self._db.get_task(task_id)

    def shutdown(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=False)

    @staticmethod
    def _format_task(rec: dict[str, Any]) -> dict[str, Any]:
        out: dict[str, Any] = {
            "task_id": rec["task_id"],
            "kind": rec["kind"],
            "state": rec["state"],
            "stage": rec["stage"],
            "pct": rec["pct"],
            "message": rec.get("message", ""),
        }
        if rec.get("page") is not None:
            out["page"] = rec["page"]
        if rec.get("page_count") is not None:
            out["page_count"] = rec["page_count"]
        if rec.get("result") is not None:
            out["result"] = rec["result"]
        if rec.get("error") is not None:
            out["error"] = rec["error"]
        return out

    def _publish(self, rec: dict[str, Any]) -> None:
        payload: dict[str, Any] = {
            "task_id": rec["task_id"],
            "kind": rec["kind"],
            "state": rec["state"],
            "stage": rec["stage"],
            "pct": rec["pct"],
            "message": rec.get("message", ""),
        }
        if rec.get("page") is not None:
            payload["page"] = rec["page"]
        if rec.get("page_count") is not None:
            payload["page_count"] = rec["page_count"]
        if rec.get("result") is not None:
            payload["result"] = rec["result"]
        if rec.get("error") is not None:
            payload["error"] = rec["error"]
        self._bus.publish("task.progress", payload)
