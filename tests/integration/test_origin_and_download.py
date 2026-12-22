"""Cross-site request protection and non-ASCII download names."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from urllib.parse import quote

from fastapi.testclient import TestClient
import pytest
from starlette.websockets import WebSocketDisconnect

from inkcraft.api.app import create_app
from inkcraft.api.origin_guard import is_trusted_origin
from inkcraft.config import Settings

LAN_DEV = "http://192.168.1.5:5173"


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    settings = Settings(
        data_dir=tmp_path / "data", fonts_dir=tmp_path / "fonts", allowed_origins=(LAN_DEV,)
    )
    with TestClient(create_app(settings), base_url="http://inkcraft.lan:8765") as c:
        yield c


@pytest.mark.parametrize(
    "origin",
    [
        "http://evil.example",
        "null",
        "http://localhost.evil.example",
        "http://127.0.0.1.evil.example:8765",
        "http://inkcraft.lan:9999",
    ],
)
def test_foreign_pages_cannot_control_the_machine(client: TestClient, origin: str) -> None:
    headers = {"Origin": origin}
    res = client.post("/api/v1/machine/estop", headers=headers)
    assert res.status_code == 403
    assert res.json()["error"]["code"] == "ORIGIN_NOT_ALLOWED"
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("ws://inkcraft.lan:8765/ws/telemetry", headers=headers):
            pass
    # Reads are not blocked, but the browser gets no permission to expose the response.
    res = client.get("/api/v1/documents", headers=headers)
    assert "access-control-allow-origin" not in res.headers


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Origin": "http://inkcraft.lan:8765"},
        {"Origin": "http://localhost:5173"},
        {"Origin": "http://127.0.0.1:8765"},
        {"Origin": LAN_DEV},
    ],
)
def test_workbench_and_scripts_keep_working(client: TestClient, headers: dict[str, str]) -> None:
    assert client.post("/api/v1/machine/estop", headers=headers).status_code == 200
    with client.websocket_connect("ws://inkcraft.lan:8765/ws/telemetry", headers=headers) as ws:
        assert ws.receive_json()["type"] == "machine.status"


def test_origin_without_host_is_rejected() -> None:
    assert not is_trusted_origin("http://evil.example", None)


@pytest.mark.parametrize("title", ["手写文稿", 'a"b\r\nX-Evil: 1'])
def test_markdown_download_with_any_title(client: TestClient, title: str) -> None:
    doc = client.post("/api/v1/documents/text", json={"title": title, "text": "你好"}).json()
    filename = doc["source"]["filename"]
    res = client.get(f"/api/v1/documents/{doc['doc_id']}/markdown", params={"download": True})
    assert res.status_code == 200
    assert "你好" in res.text
    assert "x-evil" not in res.headers
    stem = Path(filename).stem
    assert res.headers["content-disposition"].endswith(f"filename*=UTF-8''{quote(stem + '.md', safe='')}")
