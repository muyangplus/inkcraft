"""Structured JSON run log: `data/logs/inkcraft-YYYY-MM-DD.jsonl`, one object per line."""

from __future__ import annotations

import copy
from datetime import datetime
import json
import logging
from logging.handlers import QueueHandler, QueueListener
from pathlib import Path
import queue
import threading
import time
from typing import Any, TextIO

from inkcraft.core.events import EventBus

LOG_FORMAT = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
KEEP_FILES = 14

_SEVERITY = {"info": logging.INFO, "warn": logging.WARNING, "critical": logging.CRITICAL}
_JOB_LEVEL = {
    "aborted": logging.WARNING,
    "failed": logging.ERROR,
    "alarm": logging.ERROR,
    "estop": logging.ERROR,
}
_TASK_FIELDS = ("task_id", "kind", "state", "stage")


class JsonFormatter(logging.Formatter):
    """Render a record as one JSON line."""

    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created).astimezone().isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        event = getattr(record, "event", None)
        if event is not None:
            entry["event"] = event
            entry["data"] = getattr(record, "data", None)
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry, ensure_ascii=False, default=str)


class DailyFileHandler(logging.Handler):
    """Append to one file per local day and keep only the newest `keep` files.

    The date is part of the name from the start, so nothing is renamed at midnight
    (renaming an open file fails on Windows).
    """

    def __init__(self, logs_dir: Path, *, keep: int = KEEP_FILES) -> None:
        super().__init__()
        self._dir = logs_dir
        self._keep = keep
        self._day = ""
        self._stream: TextIO | None = None

    def emit(self, record: logging.LogRecord) -> None:
        try:
            day = time.strftime("%Y-%m-%d", time.localtime(record.created))
            if self._stream is None or day != self._day:
                self._open(day)
            assert self._stream is not None
            self._stream.write(self.format(record) + "\n")
            self._stream.flush()
        except Exception:
            self.handleError(record)

    def _open(self, day: str) -> None:
        self._close_stream()
        self._dir.mkdir(parents=True, exist_ok=True)
        self._stream = (self._dir / f"inkcraft-{day}.jsonl").open("a", encoding="utf-8", errors="replace")
        self._day = day
        files = sorted(self._dir.glob("inkcraft-[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9].jsonl"))
        for old in files[: -self._keep]:
            try:
                old.unlink()
            except OSError:
                pass  # still open elsewhere; retried on the next day change

    def _close_stream(self) -> None:
        stream, self._stream = self._stream, None
        if stream is not None:
            stream.close()

    def close(self) -> None:
        with self.lock:  # type: ignore[union-attr]
            self._close_stream()
        super().close()


class _JsonQueueHandler(QueueHandler):
    """Render on the calling thread, leave the disk write to the listener thread."""

    def prepare(self, record: logging.LogRecord) -> logging.LogRecord:
        line = self.format(record)
        out = copy.copy(record)
        out.msg = line
        out.args = out.exc_info = out.exc_text = out.stack_info = None
        return out


class RunLog:
    """Record server log messages and key bus events while the application runs.

    Events arrive on the GRBL streaming and E-Stop threads, so they are only queued
    there. They also skip the terminal handler, which can block (for example while
    text is selected in a Windows console).
    """

    def __init__(self, logs_dir: Path, event_bus: EventBus) -> None:
        self._bus = event_bus
        self._records: queue.SimpleQueue[Any] = queue.SimpleQueue()
        self._handler = _JsonQueueHandler(self._records)  # type: ignore[arg-type]
        self._handler.setFormatter(JsonFormatter())
        self._file = DailyFileHandler(logs_dir)
        self._listener = QueueListener(self._records, self._file)  # type: ignore[arg-type]
        self._loggers: list[logging.Logger] = []
        self._lock = threading.Lock()
        self._machine_state: str | None = None
        self._task_states: dict[str, str] = {}

    def start(self) -> None:
        # Under `uvicorn --factory` nothing configured the root logger. Adding only our
        # handler there would silence the warnings Python prints by default.
        logging.basicConfig(level=logging.INFO, format=LOG_FORMAT)
        self._listener.start()
        self._loggers = [logging.getLogger()]
        uvicorn_logger = logging.getLogger("uvicorn")
        if not uvicorn_logger.propagate:
            self._loggers.append(uvicorn_logger)
        for target in self._loggers:
            target.addHandler(self._handler)
        self._bus.add_sync_listener(self._on_event)

    def stop(self) -> None:
        if not self._loggers:
            return  # never started; QueueListener.stop() would fail on Python 3.11
        self._bus.remove_sync_listener(self._on_event)
        for target in self._loggers:
            target.removeHandler(self._handler)
        self._loggers = []
        self._listener.stop()
        self._handler.close()
        self._file.close()

    def _on_event(self, envelope: dict[str, Any]) -> None:
        kind, data = envelope["type"], envelope["data"]
        if kind == "machine.status":
            self._on_machine_status(data)
        elif kind == "task.progress":
            self._on_task(data)
        elif kind == "job.event":
            level = _JOB_LEVEL.get(data.get("event", ""), logging.INFO)
            self._record(kind, level, data.get("message") or str(data.get("event")), data)
        elif kind == "alarm":
            level = _SEVERITY.get(data.get("severity", ""), logging.WARNING)
            self._record(kind, level, data.get("message", ""), data)
        elif kind == "writer.changed":
            self._record(kind, logging.INFO, f"书写者变更：{data.get('writer_id')}", data)
        elif kind == "phone.action":
            self._record(kind, logging.INFO, f"手机操作：{data['device']} {data['action']}", data)

    def _on_machine_status(self, data: dict[str, Any]) -> None:
        """Status is polled several times a second; keep state changes only, without jogs."""
        state = data["machine_state"]
        with self._lock:
            previous = self._machine_state
            if state == previous or state == "JOGGING":
                return
            self._machine_state = state
        self._record("machine.state", logging.INFO, f"机台状态：{previous or '-'} → {state}", data)

    def _on_task(self, data: dict[str, Any]) -> None:
        task_id, state = data["task_id"], data["state"]
        with self._lock:
            if self._task_states.get(task_id) == state:
                return
            if state in ("done", "failed"):
                self._task_states.pop(task_id, None)
            else:
                self._task_states[task_id] = state
        level = logging.ERROR if state == "failed" else logging.INFO
        detail = f"：{data['message']}" if data.get("message") else ""
        # `result` can hold a whole layout summary, so it stays out of the log.
        self._record(
            "task.state", level, f"任务 {data['kind']} {state}{detail}", {k: data[k] for k in _TASK_FIELDS}
        )

    def _record(self, event: str, level: int, message: str, data: dict[str, Any]) -> None:
        record = logging.LogRecord("inkcraft.events", level, __file__, 0, message, None, None)
        record.event = event
        record.data = data
        self._handler.handle(record)
