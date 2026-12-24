"""Startup configuration, user preset files, and the event bus."""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import socket

import pytest

from inkcraft import apply_legacy_env_aliases
from inkcraft.__main__ import _find_available_port, _load_dotenv
from inkcraft.api.schemas import LayoutPreset
from inkcraft.config import Settings
from inkcraft.core.events import EventBus
from inkcraft.core.presets import PresetStore


@pytest.fixture
def clean_env(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    # Replace the whole mapping so variables set by the code under test never leak out.
    kept = {k: v for k, v in os.environ.items() if not k.startswith(("INKCRAFT_", "HANDWRITE_", "MINERU_"))}
    monkeypatch.setattr(os, "environ", kept)
    return monkeypatch


def test_dotenv_parsing_and_precedence(clean_env: pytest.MonkeyPatch, tmp_path: Path) -> None:
    os.environ["MINERU_DEVICE_MODE"] = "cpu"
    env = tmp_path / ".env"
    env.write_text(
        "\ufeff# 注释\n\nMINERU_CHUNK_PAGES = 6\nINKCRAFT_FONTS_DIR=\"/tmp/a b\"\n"
        "MINERU_DEVICE_MODE=cuda\nHANDWRITE_PORT=9001\nno_equals_sign\n",
        encoding="utf-8",
    )
    _load_dotenv(env)
    assert os.environ["MINERU_CHUNK_PAGES"] == "6"
    assert os.environ["INKCRAFT_FONTS_DIR"] == "/tmp/a b"
    assert os.environ["MINERU_DEVICE_MODE"] == "cpu"  # real environment wins over .env
    assert os.environ["INKCRAFT_PORT"] == "9001"  # legacy prefix is mapped
    _load_dotenv(tmp_path / "missing.env")


def test_new_env_names_win_over_legacy(clean_env: pytest.MonkeyPatch) -> None:
    os.environ.update({"HANDWRITE_HOST": "old", "INKCRAFT_HOST": "new"})
    apply_legacy_env_aliases()
    assert os.environ["INKCRAFT_HOST"] == "new"


def test_settings_paths_from_env_and_defaults(clean_env: pytest.MonkeyPatch, tmp_path: Path) -> None:
    os.environ.update({"INKCRAFT_ROOT_DIR": str(tmp_path), "INKCRAFT_DATA_DIR": str(tmp_path / "d"), "INKCRAFT_PORT": "9100"})
    cfg = Settings.from_env()
    assert cfg.port == 9100 and cfg.host == "127.0.0.1"
    assert cfg.FONTS_DIR == tmp_path.resolve() / "fonts"
    assert cfg.DB_PATH == (tmp_path / "d" / "app.db").resolve()
    cfg.ensure_dirs()
    assert cfg.documents_dir.is_dir() and cfg.cache_dir.is_dir()


def test_find_available_port_skips_busy_port() -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as busy:
        busy.bind(("127.0.0.1", 0))
        busy.listen()
        port = busy.getsockname()[1]
        assert _find_available_port("127.0.0.1", port) != port


def _preset(pid: str, name: str = "我的版式") -> LayoutPreset:
    return LayoutPreset(preset_id=pid, name=name, description="", config={})  # type: ignore[arg-type]


def test_preset_store_roundtrip_override_and_corrupt_file(tmp_path: Path) -> None:
    builtin, user = tmp_path / "builtin", tmp_path / "user"
    builtin.mkdir()
    shipped = [_preset("shared", "内置").model_dump(mode="json"), _preset("only_builtin").model_dump(mode="json")]
    (builtin / "all.json").write_text(json.dumps(shipped), encoding="utf-8")
    store = PresetStore(builtin, user)

    store.save(_preset("shared", "用户"))
    (user / "corrupt.json").write_text("{", encoding="utf-8")
    assert {p.preset_id: p.name for p in store.list()} == {"shared": "用户", "only_builtin": "我的版式"}

    assert store.delete("shared") is True
    assert store.delete("shared") is False
    assert {p.preset_id: p.name for p in store.list()}["shared"] == "内置"


@pytest.mark.parametrize("bad", ["../evil", "a/b", "", "带中文", "x" * 81])
def test_preset_store_rejects_unsafe_ids(tmp_path: Path, bad: str) -> None:
    store = PresetStore(tmp_path / "b", tmp_path / "u")
    with pytest.raises(ValueError):
        store.save(_preset(bad))
    assert store.delete(bad) is False


def test_event_bus_filters_serial_log_and_drops_oldest_when_full() -> None:
    async def scenario() -> None:
        bus = EventBus(max_queue_size=2)
        quiet = bus.subscribe()
        verbose = bus.subscribe(include_serial_log=True)
        bus.publish("serial.log", {"n": 0})
        for n in (1, 2, 3):
            bus.publish("job.state", {"n": n})
        await asyncio.sleep(0)
        assert [quiet.queue.get_nowait()["data"]["n"] for _ in range(2)] == [2, 3]
        assert [verbose.queue.get_nowait()["seq"] for _ in range(2)] == [3, 4]

        bus.unsubscribe(quiet)
        bus.publish("job.state", {"n": 4})
        await asyncio.sleep(0)
        assert quiet.queue.empty() and verbose.queue.qsize() == 1

    asyncio.run(scenario())


def test_a_slow_page_loses_readings_before_news() -> None:
    async def scenario() -> None:
        bus = EventBus(max_queue_size=3)
        page = bus.subscribe()
        for event in ("job.state", "machine.status", "job.progress", "attention", "machine.status", "machine.status"):
            bus.publish(event, {})
        await asyncio.sleep(0)
        assert [page.queue.get_nowait()["type"] for _ in range(3)] == ["job.state", "attention", "machine.status"]

    asyncio.run(scenario())


def test_event_bus_survives_failing_listener() -> None:
    bus = EventBus()
    seen: list[int] = []

    def boom(_event: dict) -> None:
        raise RuntimeError("listener failed")

    def record(event: dict) -> None:
        seen.append(event["seq"])

    bus.add_sync_listener(boom)
    bus.add_sync_listener(record)
    bus.publish("alarm", {})
    bus.remove_sync_listener(record)
    bus.publish("alarm", {})
    assert seen == [1] and bus.seq == 2
