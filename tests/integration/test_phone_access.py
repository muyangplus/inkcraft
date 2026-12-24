"""Phones: pairing, what they may see and do, and that nothing else is within their reach."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path
import re
import time
from typing import Any, get_args

from fastapi.testclient import TestClient
import httpx
import pytest

from inkcraft.api.app import create_app
from inkcraft.api.schemas import ComposedPage, MachineProfile, StrokeItem
from inkcraft.api.state import AppContext
from inkcraft.config import Settings
from inkcraft.gcode.compiler import CompiledGcode, compile_page_gcode
from inkcraft.grbl.controller_calibration import FramingKind
import inkcraft.phone as phone_package
from inkcraft.phone.app import create_phone_app, device_name
from inkcraft.phone.network import is_address_host, is_lan_client, lan_addresses, listen_on_free_port
from inkcraft.phone.pairing import CODE_TTL_S, IDLE_TTL_S, MAX_DEVICES, Pairing, PairingError

PROFILE = MachineProfile(profile_id="servo")
IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15"
API = "/api/v1/phone"


def _page(strokes: int = 60) -> CompiledGcode:
    items = [
        StrokeItem(id=i, kind="text", pts=[10.0 + i * 2, 10.0, 10.0 + i * 2, 60.0]) for i in range(strokes)
    ]
    return compile_page_gcode(ComposedPage(page_index=0, width_mm=210, height_mm=297, strokes=items), PROFILE)


def _wait(cond: Callable[[], Any], timeout_s: float = 15.0) -> None:
    deadline = time.monotonic() + timeout_s
    while not cond():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.01)


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    settings = Settings(data_dir=tmp_path / "data", mock_speed_multiplier=5.0, port=18765)
    with TestClient(create_app(settings), client=("127.0.0.1", 50000)) as c:
        yield c


@pytest.fixture
def ctx(client: TestClient) -> AppContext:
    return client.app.state.ctx  # type: ignore[attr-defined]


@pytest.fixture
def base(client: TestClient) -> str:
    """Address of the opened phone access, reached over a real connection."""
    status = client.post(f"{API}/open").json()
    return f"http://127.0.0.1:{status['port']}"


@pytest.fixture
def phone(client: TestClient, base: str, ctx: AppContext) -> Iterator[httpx.Client]:
    with httpx.Client(base_url=base, headers={"User-Agent": IPHONE}, trust_env=False) as http:
        res = http.post("/api/pair", json={"code": _new_code(ctx)})
        assert res.status_code == 200
        http.headers["Authorization"] = f"Bearer {res.json()['token']}"
        yield http


def _new_code(ctx: AppContext) -> str:
    return ctx.phone._pairing.new_code()


def _start_job(ctx: AppContext, pages: int = 1, strokes: int = 60) -> None:
    ctx.machine.connect("MOCK", 115200, PROFILE, mock=True)
    ctx.machine.start_job(
        "job", "ly", {i: _page(strokes) for i in range(pages)}, list(range(pages)),
        history={"document_name": "作业.docx"},
    )


# --- pairing -----------------------------------------------------------------


def test_a_code_pairs_one_phone_once() -> None:
    pairing = Pairing()
    code = pairing.new_code()
    device = pairing.authenticate(pairing.pair(code, "iPhone"))
    assert device is not None and device.name == "iPhone"
    with pytest.raises(PairingError):
        pairing.pair(code, "other")


def test_a_code_stops_working_when_replaced_or_expired() -> None:
    now = [0.0]
    pairing = Pairing(clock=lambda: now[0])
    old, new = pairing.new_code(), pairing.new_code()
    for wrong in (old, "", "x"):
        with pytest.raises(PairingError):
            pairing.pair(wrong, "phone")
    now[0] = CODE_TTL_S
    with pytest.raises(PairingError):
        pairing.pair(new, "phone")


def test_scanning_again_replaces_the_entry_of_the_same_phone() -> None:
    pairing = Pairing()
    first = pairing.pair(pairing.new_code(), "iPhone")
    second = pairing.pair(pairing.new_code(), "iPhone", first)
    assert pairing.authenticate(first) is None
    assert pairing.authenticate(second) is not None
    assert len(pairing.devices()) == 1


def test_phones_are_limited_and_forgotten_when_unused() -> None:
    now = [0.0]
    pairing = Pairing(clock=lambda: now[0])
    tokens = [pairing.pair(pairing.new_code(), "phone") for _ in range(MAX_DEVICES)]
    code = pairing.new_code()
    with pytest.raises(PairingError, match="最多"):
        pairing.pair(code, "phone")
    now[0] = IDLE_TTL_S - 1
    assert pairing.authenticate(tokens[0]) is not None
    now[0] = IDLE_TTL_S + 1
    assert pairing.authenticate(tokens[1]) is None
    assert pairing.authenticate(tokens[0]) is not None


# --- management on the computer ------------------------------------------------


def test_closed_until_opened(client: TestClient) -> None:
    status = client.get(API).json()
    assert status["open"] is False and status["port"] is None
    assert client.post(f"{API}/pairing").json()["error"]["code"] == "PHONE_ACCESS_CLOSED"


def test_open_twice_and_close(client: TestClient, base: str) -> None:
    again = client.post(f"{API}/open").json()
    assert base.endswith(f":{again['port']}")
    assert httpx.get(base, trust_env=False).status_code == 200
    assert client.post(f"{API}/close").json()["open"] is False
    with pytest.raises(httpx.TransportError):
        httpx.get(base, trust_env=False)


def test_links_lead_to_the_page_and_pair(client: TestClient, base: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("inkcraft.phone.service.lan_addresses", lambda: ["192.168.1.5", "10.0.0.2"])
    res = client.post(f"{API}/pairing").json()
    port = base.rpartition(":")[2]
    assert [link["address"] for link in res["links"]] == ["192.168.1.5", "10.0.0.2"]
    page, _, code = res["links"][0]["url"].partition("#code=")
    assert page == f"http://192.168.1.5:{port}/"
    assert httpx.post(f"{base}/api/pair", json={"code": code}, trust_env=False).status_code == 200


def test_removing_or_closing_ends_the_access(client: TestClient, phone: httpx.Client) -> None:
    device = client.get(API).json()["devices"][0]
    assert device["name"] == "iPhone"
    assert phone.get("/api/state").status_code == 200
    assert client.delete(f"{API}/devices/{device['device_id']}").json() == {"deleted": True}
    assert phone.get("/api/state").status_code == 401
    assert client.get(API).json()["devices"] == []


def test_closing_forgets_the_phones(client: TestClient, phone: httpx.Client) -> None:
    client.post(f"{API}/close")
    client.post(f"{API}/open")
    assert phone.get("/api/state").status_code == 401


def test_only_this_computer_manages_the_access(client: TestClient) -> None:
    other = TestClient(client.app, client=("192.168.1.20", 50000))
    for method, path in (("GET", ""), ("POST", "/open"), ("POST", "/close"), ("POST", "/pairing"), ("DELETE", "/devices/x")):
        assert other.request(method, API + path).json()["error"]["code"] == "LOCAL_ONLY"


# --- what a phone can do ---------------------------------------------------------


def test_everything_but_the_page_needs_pairing(ctx: AppContext, base: str) -> None:
    _start_job(ctx)
    with httpx.Client(base_url=base, trust_env=False) as http:
        for headers in ({}, {"Authorization": "Bearer wrong"}, {"Authorization": "Bearer"}):
            assert http.get("/api/state", headers=headers).status_code == 401
            assert http.post("/api/pause", json={"job_id": "job"}, headers=headers).status_code == 401
            assert http.post("/api/estop", headers=headers).status_code == 401
        assert http.post("/api/pair", json={"code": "wrong"}).status_code == 403
        assert http.post("/api/pair", content=b"x" * 100_000).status_code == 403
        assert http.post("/api/pair", json=["code"]).status_code == 403
    assert ctx.machine.machine_state.value == "RUNNING"


def test_a_phone_reaches_nothing_that_moves_the_machine(client: TestClient, phone: httpx.Client) -> None:
    paths = client.app.openapi()["paths"]  # type: ignore[attr-defined]
    for path, operations in paths.items():
        for method in operations:
            assert phone.request(method, path.replace("{", "").replace("}", "")).status_code == 404
    for path in ("/mcp", "/ws/telemetry", "/docs", "/openapi.json", "/../app.py", "/static/index.html"):
        assert phone.get(path).status_code == 404
    for path in ("resume", "start", "unlock", "paper-ready", "jog"):
        assert phone.post(f"/api/{path}", json={"job_id": "job"}).status_code == 404


def test_progress_and_pause(ctx: AppContext, phone: httpx.Client) -> None:
    idle = phone.get("/api/state").json()
    assert idle["machine_state"] == "DISCONNECTED" and idle["job"] is None

    _start_job(ctx)
    _wait(lambda: phone.get("/api/state").json()["job"]["pct"] > 0)
    state = phone.get("/api/state").json()
    assert state["machine_state"] == "RUNNING" and state["mock"] is True
    job = state["job"]
    assert job["document_name"] == "作业.docx"
    assert (job["page_number"], job["page_position"], job["page_count"]) == (1, 1, 1)
    assert job["eta_s"] > 0

    assert phone.post("/api/pause", json={"job_id": "another"}).status_code == 409
    assert ctx.machine.machine_state.value == "RUNNING"
    assert phone.post("/api/pause", json={"job_id": "job"}).json() == {"machine_state": "PAUSED"}
    assert ctx.machine.machine_state.value == "PAUSED"


def test_waiting_for_paper_calls_for_the_person(ctx: AppContext, phone: httpx.Client) -> None:
    _start_job(ctx, pages=2, strokes=1)
    _wait(lambda: phone.get("/api/state").json()["machine_state"] == "PAPER_CHANGE")
    state = phone.get("/api/state").json()
    assert state["attention"]["kind"] == "paper" and "第 2 页" in state["attention"]["message"]
    assert phone.post("/api/pause", json={"job_id": "job"}).status_code == 409


def test_estop_stops_and_tells_the_workbench(ctx: AppContext, phone: httpx.Client) -> None:
    seen: list[dict[str, Any]] = []
    ctx.event_bus.add_sync_listener(lambda env: seen.append(env) if env["type"] == "phone.action" else None)
    _start_job(ctx)
    assert phone.post("/api/estop").json() == {"machine_state": "ESTOPPED"}
    assert ctx.machine.machine_state.value == "ESTOPPED"
    assert [env["data"] for env in seen] == [{"action": "estop", "device": "iPhone"}]


def test_estop_does_not_wait_for_other_requests(ctx: AppContext, phone: httpx.Client) -> None:
    _start_job(ctx)
    with ctx.machine._op_lock:  # as while another operation waits for the machine
        assert phone.post("/api/estop", timeout=3.0).json() == {"machine_state": "ESTOPPED"}


# --- network ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("source", "host", "status"),
    [
        ("192.168.1.20", "192.168.1.5:8766", 200),
        ("10.1.2.3", "10.1.2.1:8766", 200),
        ("8.8.8.8", "192.168.1.5:8766", 403),
        ("192.168.1.20", "evil.example:8766", 403),
        ("192.168.1.20", "localhost:8766", 403),
    ],
)
def test_only_the_local_network_by_address(ctx: AppContext, source: str, host: str, status: int) -> None:
    app = create_phone_app(ctx, Pairing())
    res = TestClient(app, client=(source, 50000)).get("/", headers={"Host": host})
    assert res.status_code == status
    assert "default-src 'none'" in res.headers["content-security-policy"]


def test_a_busy_port_is_skipped() -> None:
    first = listen_on_free_port(18900)
    port = first.getsockname()[1]
    second = listen_on_free_port(port)
    try:
        assert second.getsockname()[1] > port
    finally:
        first.close()
        second.close()


def test_addresses_of_virtual_networks_are_left_out(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("inkcraft.phone.network._outgoing_address", lambda: "198.18.0.1")
    monkeypatch.setattr("inkcraft.phone.network._host_addresses", lambda: {"127.0.1.1", "172.20.0.1", "8.8.8.8"})
    monkeypatch.setattr("inkcraft.phone.network._interface_addresses", lambda: {"169.254.1.1", "192.168.1.5"})
    assert lan_addresses() == ["192.168.1.5", "172.20.0.1"]


def test_address_checks() -> None:
    assert is_lan_client("192.168.1.2") and is_lan_client("127.0.0.1")
    assert not is_lan_client("1.1.1.1") and not is_lan_client("testclient")
    assert is_address_host("192.168.1.2:8766") and is_address_host("192.168.1.2")
    assert not is_address_host("a.example") and not is_address_host(None)


@pytest.mark.parametrize(
    ("user_agent", "name"),
    [
        (IPHONE, "iPhone"),
        ("Mozilla/5.0 (Linux; Android 14; 23127PN0CC Build/UKQ1) AppleWebKit/537.36", "23127PN0CC"),
        ("Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 Chrome/130", "安卓手机"),
        ("curl/8", "其他设备"),
    ],
)
def test_device_names(user_agent: str, name: str) -> None:
    assert device_name(user_agent) == name


def test_the_page_names_every_calibration_drawing() -> None:
    script = (Path(phone_package.__file__).parent / "static/phone.js").read_text(encoding="utf-8")
    block = re.search(r"FRAMING_LABEL = \{(.*?)\}", script, re.S)
    assert block
    assert set(re.findall(r"(\w+):", block[1])) == set(get_args(FramingKind)) - {"frame"}
