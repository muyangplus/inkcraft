"""MCP tools for AI assistants: the layout workflow, and what they must never be able to do."""

from __future__ import annotations

import base64
from collections.abc import Iterator
import io
import json
from pathlib import Path
import sys
import threading
import time
from typing import Any

from fastapi.testclient import TestClient
import httpx
from mcp import Client, StdioServerParameters
from PIL import Image
import pytest
import uvicorn

from inkcraft.api.app import create_app
from inkcraft.config import Settings

ROOT = Path(__file__).resolve().parents[2]
INITIALIZE = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "test", "version": "1"},
    },
}
MCP_HEADERS = {"Accept": "application/json, text/event-stream"}


def _settings(tmp_path: Path, **kwargs: Any) -> Settings:
    return Settings(fonts_dir=ROOT / "fonts", data_dir=tmp_path / "data", **kwargs)


@pytest.fixture
def base_url(tmp_path: Path) -> Iterator[str]:
    server = uvicorn.Server(uvicorn.Config(create_app(_settings(tmp_path)), port=0, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 20
    while not server.started:
        assert thread.is_alive() and time.monotonic() < deadline
        time.sleep(0.02)
    yield f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"
    server.should_exit = True
    thread.join(timeout=10)


@pytest.fixture(params=["http", "stdio"])
def client(request: pytest.FixtureRequest, base_url: str) -> Client:
    if request.param == "http":
        return Client(f"{base_url}/mcp")
    args = ["-m", "inkcraft.mcp_server", "--url", base_url]
    env = {"PYTHONPATH": f"{ROOT / 'backend'}:{ROOT / 'packages/hwfont_sdk'}"}
    return Client(StdioServerParameters(command=sys.executable, args=args, env=env))


async def _call(client: Client, tool: str, **arguments: Any) -> Any:
    result = await client.call_tool(tool, arguments)
    assert not result.is_error, result.content
    return json.loads(result.content[0].text)


async def _error(client: Client, tool: str, **arguments: Any) -> str:
    result = await client.call_tool(tool, arguments)
    assert result.is_error
    return result.content[0].text


async def test_document_to_workbench(client: Client, base_url: str, tmp_path: Path) -> None:
    async with client:
        doc = await _call(client, "create_document", title="兰亭", markdown="永和九年，岁在癸丑 龘")
        layout = await _call(
            client, "compose_layout", doc_id=doc["doc_id"], page_size="A5", font_size_mm=7, line_spacing=1.8
        )
        assert layout["state"] == "done" and layout["page_count"] == 1
        assert "龘" in layout["missing_characters"]
        config = httpx.get(f"{base_url}/api/v1/layouts/{layout['layout_id']}").json()["config"]
        assert config["page"]["width_mm"] == 148
        assert (config["text"]["font_size_mm"], config["text"]["line_spacing"]) == (7, 1.8)

        preview = (await client.call_tool("preview_page", {"layout_id": layout["layout_id"]})).content[0]
        image = Image.open(io.BytesIO(base64.b64decode(preview.data)))
        assert image.height == 1400 and image.getextrema()[0] < 100  # there is ink on the page
        assert "只有 1 页" in await _error(client, "preview_page", layout_id=layout["layout_id"], page=2)

        await _call(client, "send_to_workbench", layout_id=layout["layout_id"], note="请核对")
        handoff = httpx.get(f"{base_url}/api/v1/handoff").json()["handoff"]
        assert (handoff["layout_id"], handoff["note"]) == (layout["layout_id"], "请核对")

        source = tmp_path / "作业.md"
        source.write_text("# 作业\n\n第一题", encoding="utf-8")
        imported = await _call(client, "import_document", path=str(source))
        text = await client.call_tool("read_document", {"doc_id": imported["doc_id"]})
        assert "第一题" in text.content[0].text
        await _call(client, "update_document", doc_id=imported["doc_id"], markdown="# 作业\n\n第二题")
        text = await client.call_tool("read_document", {"doc_id": imported["doc_id"]})
        assert "第二题" in text.content[0].text and "第一题" not in text.content[0].text


async def test_assistant_can_stop_the_machine_but_not_start_it(base_url: str) -> None:
    async with Client(f"{base_url}/mcp") as client:
        names = {tool.name for tool in (await client.list_tools()).tools}
        # Adding a tool that writes or moves needs a deliberate decision, not just a new line here.
        assert names == {
            "list_documents", "read_document", "create_document", "update_document", "import_document",
            "list_writers", "list_presets", "compose_layout", "wait_for_task", "preview_page",
            "send_to_workbench", "get_machine_status", "pause_writing", "emergency_stop",
        }  # fmt: skip
        assert (await _call(client, "get_machine_status"))["machine_state"] == "DISCONNECTED"
        assert "没有正在进行" in await _error(client, "pause_writing")

        httpx.post(f"{base_url}/api/v1/machine/connect", json={"port": "MOCK", "mock": True}).raise_for_status()
        doc = await _call(client, "create_document", title="长文", markdown="永和九年岁在癸丑" * 40)
        layout = await _call(client, "compose_layout", doc_id=doc["doc_id"])
        await _call(client, "send_to_workbench", layout_id=layout["layout_id"])
        status = await _call(client, "get_machine_status")
        assert status["machine_state"] == "IDLE" and status["job"] is None

        httpx.post(f"{base_url}/api/v1/jobs", json={"layout_id": layout["layout_id"]}).raise_for_status()
        assert (await _call(client, "get_machine_status"))["job"]["current_page"] == 1
        await _call(client, "pause_writing")
        await _call(client, "emergency_stop")
        assert (await _call(client, "get_machine_status"))["machine_state"] == "ESTOPPED"


async def test_bad_input_is_explained(base_url: str, tmp_path: Path) -> None:
    secret = tmp_path / "id_rsa"
    secret.write_text("secret")
    async with Client(f"{base_url}/mcp") as client:
        assert "仅支持" in await _error(client, "import_document", path=str(secret))
        assert "绝对路径" in await _error(client, "import_document", path="notes.md")
        assert "网络路径" in await _error(client, "import_document", path="\\\\evil.example\\share\\a.md")
        assert "找不到文件" in await _error(client, "import_document", path=str(tmp_path / "none.md"))
        assert "文档不存在" in await _error(client, "read_document", doc_id="doc_none")
        assert "版式预设" in await _error(client, "compose_layout", doc_id="doc_demo", preset_id="none")
        await _error(client, "read_document", doc_id="../machine/ports?")


async def test_requested_size_wins_over_the_preset(base_url: str) -> None:
    async with Client(f"{base_url}/mcp") as client:
        layout = await _call(
            client, "compose_layout", doc_id="doc_demo", preset_id="first_a_rest_b", font_size_mm=7.5
        )
    config = httpx.get(f"{base_url}/api/v1/layouts/{layout['layout_id']}").json()["config"]
    assert config["text"]["font_size_mm"] == 7.5
    assert config["page_rules"]["strategy"] == "first_and_rest"
    assert {config["page_rules"][rule]["font_size_mm"] for rule in ("first_page", "rest_pages")} == {None}


async def test_stdio_bridge_reports_a_stopped_workbench() -> None:
    args = ["-m", "inkcraft.mcp_server", "--url", "http://127.0.0.1:9"]
    env = {"PYTHONPATH": f"{ROOT / 'backend'}:{ROOT / 'packages/hwfont_sdk'}"}
    async with Client(StdioServerParameters(command=sys.executable, args=args, env=env)) as client:
        assert "请先启动" in await _error(client, "list_documents")


@pytest.mark.parametrize(
    ("headers", "status"),
    [
        ({}, 200),
        ({"Origin": "http://localhost:6274"}, 200),
        ({"Origin": "http://evil.example"}, 403),
        # DNS rebinding: a website's own name resolving to this computer (refused app-wide)
        ({"Host": "evil.example:8765", "Origin": "http://evil.example:8765"}, 403),
        # A LAN name may open the workbench, but /mcp keeps its own stricter Host check
        ({"Host": "desk.lan:8765"}, 421),
    ],
)
def test_websites_cannot_reach_the_tools(tmp_path: Path, headers: dict[str, str], status: int) -> None:
    with TestClient(create_app(_settings(tmp_path)), base_url="http://127.0.0.1:8765") as client:
        assert client.post("/mcp", json=INITIALIZE, headers=MCP_HEADERS | headers).status_code == status


def test_no_file_access_when_exposed_and_can_be_disabled(tmp_path: Path) -> None:
    listing = INITIALIZE | {"method": "tools/list", "params": {}}
    with TestClient(create_app(_settings(tmp_path, host="0.0.0.0")), base_url="http://127.0.0.1:8765") as client:
        body = client.post("/mcp", json=listing, headers=MCP_HEADERS).text
        assert "create_document" in body and "import_document" not in body
    with TestClient(create_app(_settings(tmp_path, mcp_enabled=False)), base_url="http://127.0.0.1:8765") as client:
        assert client.post("/mcp", json=INITIALIZE, headers=MCP_HEADERS).status_code == 503


def test_handoff_lifecycle(tmp_path: Path) -> None:
    with TestClient(create_app(_settings(tmp_path))) as client:
        assert client.post("/api/v1/handoff", json={"layout_id": "ly_none"}).status_code == 404
        created = client.post("/api/v1/layouts", json={"doc_id": "doc_demo"}).json()
        deadline = time.monotonic() + 20
        while client.get(f"/api/v1/tasks/{created['task_id']}").json()["state"] != "done":
            assert time.monotonic() < deadline
            time.sleep(0.05)
        body = {"layout_id": created["layout_id"]}
        with client.websocket_connect("/ws/telemetry") as ws:
            first = client.post("/api/v1/handoff", json=body).json()["handoff"]
            while (event := ws.receive_json())["type"] != "layout.handoff":
                pass
            assert event["data"]["handoff"] == first
        second = client.post("/api/v1/handoff", json=body).json()["handoff"]
        # Answering an offer that was replaced must not discard the new one.
        assert client.delete(f"/api/v1/handoff/{first['handoff_id']}").json() == {"deleted": False}
        assert client.get("/api/v1/handoff").json()["handoff"] == second
        assert client.delete(f"/api/v1/handoff/{second['handoff_id']}").json() == {"deleted": True}
        assert client.get("/api/v1/handoff").json()["handoff"] is None
        assert client.get("/api/v1/machine/status").status_code == 200
