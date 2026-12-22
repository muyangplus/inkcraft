"""Daily structured run log under `data/logs/`."""

from __future__ import annotations

import json
import logging
from pathlib import Path
import time
from typing import Any

from fastapi.testclient import TestClient
import pytest

from inkcraft.api.app import create_app
from inkcraft.config import Settings
from inkcraft.core.events import EventBus
from inkcraft.core.logfile import DailyFileHandler, RunLog

ROOT = Path(__file__).resolve().parents[2]
API = "/api/v1"


def _read(logs_dir: Path) -> list[dict[str, Any]]:
    return [
        json.loads(line)
        for path in sorted(logs_dir.glob("*.jsonl"))
        for line in path.read_text(encoding="utf-8").splitlines()
    ]


def _record(message: str, when: str) -> logging.LogRecord:
    record = logging.LogRecord("inkcraft.test", logging.INFO, __file__, 1, message, None, None)
    record.created = time.mktime(time.strptime(when, "%Y-%m-%d %H:%M:%S"))
    return record


def test_new_file_each_day_and_old_files_pruned(tmp_path: Path) -> None:
    (tmp_path / "inkcraft-2026-01-01.jsonl").write_text("old\n", encoding="utf-8")
    (tmp_path / "inkcraft-notes.jsonl").write_text("mine\n", encoding="utf-8")
    handler = DailyFileHandler(tmp_path, keep=2)
    handler.handle(_record("a", "2026-03-01 23:59:59"))
    handler.handle(_record("b", "2026-03-02 00:00:01"))
    handler.handle(_record("c", "2026-03-02 12:00:00"))
    handler.close()

    assert {p.name for p in tmp_path.iterdir()} == {
        "inkcraft-notes.jsonl",
        "inkcraft-2026-03-01.jsonl",
        "inkcraft-2026-03-02.jsonl",
    }
    assert (tmp_path / "inkcraft-2026-03-02.jsonl").read_text(encoding="utf-8").split() == ["b", "c"]


def test_records_messages_tracebacks_and_filtered_events(tmp_path: Path) -> None:
    bus = EventBus()
    log = RunLog(tmp_path, bus)
    log.stop()  # harmless before start
    root_handlers = list(logging.getLogger().handlers)
    log.start()
    try:
        raise ValueError("坏\n数据")
    except ValueError:
        logging.getLogger("inkcraft.test").exception("解析 %s 失败", "a.docx")
    for state in ("IDLE", "IDLE", "JOGGING", "IDLE", "RUNNING"):
        bus.publish("machine.status", {"machine_state": state})
    task = {"task_id": "t1", "kind": "compose", "stage": "x", "message": ""}
    for state in ("pending", "running", "running"):
        bus.publish("task.progress", {**task, "state": state})
    bus.publish("task.progress", {**task, "state": "failed", "message": "缺字", "result": {"big": 1}})
    bus.publish("alarm", {"code": 2, "message": "软限位", "severity": "critical"})
    bus.publish("serial.log", {"dir": "tx", "line": "?"})
    log.stop()
    logging.getLogger("inkcraft.test").error("after stop")
    bus.publish("alarm", {"code": 2, "message": "after stop", "severity": "critical"})

    first, *events = _read(tmp_path)
    assert first["message"] == "解析 a.docx 失败" and first["level"] == "ERROR"
    assert "ValueError: 坏\n数据" in first["exception"]
    assert [(e["event"], e["level"], e["message"]) for e in events] == [
        ("machine.state", "INFO", "机台状态：- → IDLE"),
        ("machine.state", "INFO", "机台状态：IDLE → RUNNING"),
        ("task.state", "INFO", "任务 compose pending"),
        ("task.state", "INFO", "任务 compose running"),
        ("task.state", "ERROR", "任务 compose failed：缺字"),
        ("alarm", "CRITICAL", "软限位"),
    ]
    assert "result" not in events[4]["data"]
    assert logging.getLogger().handlers == root_handlers


def test_unwritable_log_dir_does_not_break_callers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(logging, "raiseExceptions", False)
    blocker = tmp_path / "logs"
    blocker.write_text("not a directory", encoding="utf-8")
    bus = EventBus()
    log = RunLog(blocker, bus)
    log.start()
    bus.publish("alarm", {"code": 1, "message": "x", "severity": "warn"})
    log.stop()
    assert blocker.read_text(encoding="utf-8") == "not a directory"


def test_server_session_is_logged_through_shutdown(tmp_path: Path) -> None:
    settings = Settings(
        root_dir=ROOT,
        data_dir=tmp_path / "data",
        frontend_dist_dir=tmp_path / "no_dist",
        mock_speed_multiplier=20.0,
    )
    with TestClient(create_app(settings)) as client:
        body = {"port": "MOCK", "profile_id": "corexy_servo_a4", "mock": True}
        assert client.post(f"{API}/machine/connect", json=body).status_code == 200
        client.post(f"{API}/machine/estop")
        logging.getLogger("uvicorn.error").error("from uvicorn")

    entries = _read(settings.logs_dir)
    states = [e["data"]["machine_state"] for e in entries if e.get("event") == "machine.state"]
    assert "IDLE" in states and "ESTOPPED" in states and states[-1] == "DISCONNECTED"
    assert any(e.get("event") == "alarm" and e["data"]["code"] == "ESTOP" for e in entries)
    assert [e["message"] for e in entries].count("from uvicorn") == 1
