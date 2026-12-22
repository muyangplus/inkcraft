"""Cross-site request protection and non-ASCII download names."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
import threading
import time
from urllib.parse import quote

from fastapi.testclient import TestClient
import pytest
from starlette.websockets import WebSocketDisconnect

from inkcraft.api.app import create_app
from inkcraft.api.origin_guard import is_trusted_host, is_trusted_origin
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


@pytest.mark.parametrize("host", ["evil.example:8765", "127.0.0.1.evil.example", "localhost.evil.example:8765"])
def test_website_whose_domain_resolves_to_this_computer_is_rejected(client: TestClient, host: str) -> None:
    """DNS rebinding makes such a page look same-origin, so it could read documents and move the pen."""
    headers = {"Host": host, "Origin": f"http://{host}"}
    for res in (
        client.get("/api/v1/documents", headers=headers),
        client.post("/api/v1/machine/estop", headers=headers),
    ):
        assert res.status_code == 403
        assert res.json()["error"]["code"] == "HOST_NOT_ALLOWED"
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/ws/telemetry", headers=headers):
            pass


@pytest.mark.parametrize(
    ("host", "trusted"),
    [
        ("127.0.0.1:8765", True),
        ("[::1]:8765", True),
        ("192.168.1.5:8765", True),
        ("LOCALHOST:8765", True),
        ("my-pc:8765", True),
        ("my-pc.local", True),
        ("ink.example.com", True),
        ("example.com", False),
        ("", False),
        ("[::1", False),
    ],
)
def test_trusted_hosts(host: str, trusted: bool) -> None:
    assert is_trusted_host(host, ("https://ink.example.com",)) is trusted


def test_estop_is_not_queued_behind_requests_waiting_for_the_machine(client: TestClient) -> None:
    """Moves clicked while the machine is busy fill the shared thread pool."""
    ctx = client.app.state.ctx
    release = threading.Event()
    called = threading.Event()
    ctx.machine.jog = lambda *a, **k: {"accepted": release.wait(10)}
    ctx.machine.estop = lambda: (called.set(), {"machine_state": "ESTOPPED"})[1]
    waiting = [
        threading.Thread(target=client.post, args=("/api/v1/machine/jog",), kwargs={"json": {"dx": 1, "dy": 0}})
        for _ in range(40)
    ]
    try:
        for t in waiting:
            t.start()
        time.sleep(0.5)
        with client.websocket_connect("ws://inkcraft.lan:8765/ws/telemetry") as ws:
            ws.send_json({"type": "jog", "data": {"dx": 1, "dy": 0}})
            ws.send_json({"type": "jog.cancel"})
            ws.send_json({"type": "estop"})
            assert called.wait(3.0), "WebSocket E-Stop is stuck"
            called.clear()
            assert client.post("/api/v1/machine/estop").json() == {"machine_state": "ESTOPPED"}
            assert client.post("/api/v1/machine/jog/cancel").json() == {"accepted": True}
            assert called.is_set() and not release.is_set()
            release.set()
    finally:
        release.set()
        for t in waiting:
            t.join(10)
