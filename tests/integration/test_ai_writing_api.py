"""Writing with a language model, against a fake provider on this computer."""

from __future__ import annotations

import ast
from collections.abc import Iterator
import contextlib
import json
import logging
import os
from pathlib import Path
import socket
import stat
import threading
import time
from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient
import httpx2
import pytest
import uvicorn

from fake_ai_provider import FakeProvider, Reply, anthropic_events, error, openai_events
from inkcraft.ai_writing import service
from inkcraft.api.app import create_app
from inkcraft.config import Settings

KEY = "sk-test-Zq81LmN0pXy7"
SECRET_TEXT = "只有作者知道的正文"
ROOT = Path(__file__).resolve().parents[2]
API = "/api/v1/ai"


@pytest.fixture
def provider() -> Iterator[FakeProvider]:
    fake = FakeProvider()
    yield fake
    fake.close()


@pytest.fixture(scope="module")
def data_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("ai") / "data"


@pytest.fixture(scope="module")
def app(data_dir: Path) -> FastAPI:
    # One application for all tests, because starting it takes longer than most of them
    return create_app(Settings(data_dir=data_dir, fonts_dir=data_dir.parent / "fonts", mcp_enabled=False))


@pytest.fixture(scope="module")
def shared_client(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app, client=("127.0.0.1", 5000)) as c:
        yield c


@pytest.fixture
def client(shared_client: TestClient, data_dir: Path) -> TestClient:
    for path in data_dir.glob("ai_*"):
        path.unlink()
    return shared_client


def _save(client: Any, base_url: str, protocol: str = "openai", **changes: Any) -> Any:
    body = {"protocol": protocol, "base_url": base_url, "model": "m-1", "max_output_tokens": 1000, **changes}
    return client.put(f"{API}/settings", json=body)


def _enable(client: Any, base_url: str, protocol: str = "openai", key: str = KEY) -> dict[str, Any]:
    saved = _save(client, base_url, protocol, api_key=key)
    assert saved.status_code == 200, saved.text
    accepted = client.put(
        f"{API}/consent", json={"accepted": True, "request_url": saved.json()["request_url"]}
    )
    assert accepted.json()["ready"] is True
    return accepted.json()


def _body(settings: dict[str, Any], **changes: Any) -> dict[str, Any]:
    return {
        "action": "polish",
        "text": SECRET_TEXT,
        "request_url": settings["request_url"],
        "model": settings["model"],
        **changes,
    }


def _generate(client: TestClient, settings: dict[str, Any], **changes: Any) -> list[dict[str, Any]]:
    response = client.post(f"{API}/generate", json=_body(settings, **changes))
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("application/x-ndjson")
    return [json.loads(line) for line in response.text.splitlines()]


def _text(events: list[dict[str, Any]]) -> str:
    return "".join(e["text"] for e in events if e["type"] == "delta")


def _error(client: TestClient, settings: dict[str, Any]) -> dict[str, Any]:
    last = _generate(client, settings)[-1]
    assert last["type"] == "error", last
    return last


# ---------------------------------------------------------------------------
# Settings, key and consent
# ---------------------------------------------------------------------------


def test_nothing_is_chosen_or_enabled_by_default(client: TestClient) -> None:
    status = client.get(f"{API}/settings").json()
    assert status["protocol"] is None and status["request_url"] is None
    assert not (status["ready"] or status["confirmed"] or status["has_key"])
    refused = client.post(
        f"{API}/generate", json={"action": "draft", "instruction": "x", "request_url": "", "model": ""}
    )
    assert refused.status_code == 409
    assert refused.json()["error"]["code"] == "AI_NOT_CONFIGURED"


def test_consent_is_needed_before_anything_is_sent(client: TestClient, provider: FakeProvider) -> None:
    settings = _save(client, provider.url, api_key=KEY).json()
    assert settings["has_key"] and not settings["ready"]
    refused = client.post(f"{API}/generate", json=_body(settings))
    assert refused.json()["error"]["code"] == "AI_NOT_CONFIRMED"
    stale = client.put(f"{API}/consent", json={"accepted": True, "request_url": "https://other.example/v1"})
    assert stale.json()["error"]["code"] == "AI_SETTINGS_CHANGED"
    assert provider.requests == []

    settings = _enable(client, provider.url)
    withdrawn = client.put(f"{API}/consent", json={"accepted": False, "request_url": settings["request_url"]})
    assert not withdrawn.json()["ready"]


def test_a_new_address_drops_the_key_and_the_consent(client: TestClient, provider: FakeProvider) -> None:
    _enable(client, provider.url)
    same = _save(client, provider.url + "/", model="m-2").json()
    assert same["ready"], "changing only the model keeps key and consent"

    other = FakeProvider()
    try:
        moved = _save(client, other.url).json()
        assert not moved["has_key"] and not moved["confirmed"]
        # A local server needs no key, so this is sent, but without the old one
        moved = client.put(
            f"{API}/consent", json={"accepted": True, "request_url": moved["request_url"]}
        ).json()
        assert _text(_generate(client, moved)) == "你好"
        assert KEY not in json.dumps([r.headers for r in other.requests])
    finally:
        other.close()
    back = _save(client, provider.url).json()
    assert not back["has_key"] and not back["confirmed"]


def test_changing_the_protocol_also_drops_the_key(client: TestClient, provider: FakeProvider) -> None:
    _enable(client, provider.url)
    changed = _save(client, provider.url, "anthropic").json()
    assert not changed["has_key"] and not changed["confirmed"] and changed["key_required"]


def test_a_key_file_for_another_address_is_not_used(client: TestClient, data_dir: Path) -> None:
    """Even if the settings file is edited by hand or a write was interrupted."""
    _save(client, "https://one.example/v1", api_key=KEY)
    path = data_dir / "ai_settings.json"
    path.write_text(path.read_text().replace("one.example", "two.example"))
    status = client.get(f"{API}/settings").json()
    assert status["base_url"] == "https://two.example/v1" and not status["has_key"]


def test_key_is_never_returned_and_can_be_cleared(
    client: TestClient, provider: FakeProvider, data_dir: Path
) -> None:
    _enable(client, provider.url)
    answers = [client.get(f"{API}/settings").text, _save(client, provider.url).text]
    for text in answers:
        assert '"has_key":true' in text
        assert KEY not in text and KEY[:6] not in text and KEY[-4:] not in text
    cleared = client.delete(f"{API}/key").json()
    assert not cleared["has_key"]
    leftovers = [p for p in (data_dir).rglob("*") if p.is_file() and KEY.encode() in p.read_bytes()]
    assert leftovers == []


@pytest.mark.skipif(os.name == "nt", reason="Windows has no POSIX file modes")
def test_key_file_is_readable_by_its_owner_only(client: TestClient, data_dir: Path) -> None:
    old_umask = os.umask(0)
    try:
        status = _save(client, "https://api.example.com/v1", api_key=KEY).json()
    finally:
        os.umask(old_umask)
    assert status["key_is_private"] is True
    assert stat.S_IMODE((data_dir / "ai_key.json").stat().st_mode) == 0o600
    assert not list((data_dir).glob("*.tmp"))


@pytest.mark.parametrize(
    "address",
    [
        "http://api.example.com/v1",
        "http://192.168.1.5:11434/v1",
        "http://localhost.evil.example/v1",
        "http://127.0.0.1@evil.example/v1",
        "https://user:secret@api.example.com/v1",
        "https://api.example.com/v1?key=abc",
        "https://api.example.com/v1#x",
        "https://api.example.com\\@evil.example",
        "https://api.exam ple.com",
        "ftp://api.example.com",
        "api.example.com/v1",
        "https://",
        "https://api.example.com:99999/v1",
    ],
)
def test_unsafe_addresses_are_refused(client: TestClient, address: str) -> None:
    refused = _save(client, address)
    assert refused.status_code == 422, refused.text
    assert refused.json()["error"]["code"] == "AI_BAD_ADDRESS"


@pytest.mark.parametrize(
    ("protocol", "typed", "sent_to"),
    [
        ("openai", "https://API.example.com/v1/", "https://api.example.com/v1/chat/completions"),
        (
            "openai",
            "https://api.example.com/v1/chat/completions",
            "https://api.example.com/v1/chat/completions",
        ),
        ("anthropic", "https://api.example.com", "https://api.example.com/v1/messages"),
        ("anthropic", "https://api.example.com/v1/messages", "https://api.example.com/v1/messages"),
        ("anthropic", "https://api.example.com/v1/", "https://api.example.com/v1/messages"),
        ("openai", "http://[::1]:11434/v1", "http://[::1]:11434/v1/chat/completions"),
    ],
)
def test_addresses_copied_from_documentation_work(
    client: TestClient, protocol: str, typed: str, sent_to: str
) -> None:
    assert _save(client, typed, protocol).json()["request_url"] == sent_to


def test_presets_are_valid_addresses(client: TestClient) -> None:
    for preset in client.get(f"{API}/settings").json()["presets"]:
        saved = _save(client, preset["base_url"], preset["protocol"]).json()
        assert saved["base_url"] == preset["base_url"]


def test_rejected_input_is_not_repeated(client: TestClient) -> None:
    for refused in (
        _save(client, "https://api.example.com", api_key=KEY + " 密钥"),
        _save(client, "https://api.example.com", api_key=KEY * 100),
        _save(client, "https://api.example.com", api_key=KEY, max_output_tokens=1),
        _save(client, "https://api.example.com", api_key=[KEY]),
        client.post(f"{API}/generate", json={"action": "bad", "text": SECRET_TEXT, "instruction": KEY}),
    ):
        assert refused.status_code == 422
        assert KEY[:8] not in refused.text and SECRET_TEXT not in refused.text


def test_only_this_computer_and_its_own_pages_may_use_it(app: FastAPI, client: TestClient) -> None:
    remote = TestClient(app, client=("192.168.1.9", 5000))
    assert remote.get(f"{API}/settings").json()["error"]["code"] == "LOCAL_ONLY"
    assert _save(remote, "https://api.example.com").status_code == 403
    assert remote.delete(f"{API}/key").status_code == 403
    assert remote.post(f"{API}/generate", json=_body({"request_url": "", "model": ""})).status_code == 403

    evil = {"Origin": "http://evil.example"}
    rebound = {"Host": "evil.example", "Origin": "http://evil.example"}
    for headers in (evil, rebound):
        assert client.delete(f"{API}/key", headers=headers).status_code == 403
        assert client.put(f"{API}/settings", headers=headers, json={}).status_code == 403
        assert client.put(f"{API}/consent", headers=headers, json={}).status_code == 403
        assert client.post(f"{API}/generate", headers=headers, json={}).status_code == 403


# ---------------------------------------------------------------------------
# Generation
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("protocol", ["openai", "anthropic"])
def test_text_is_streamed(client: TestClient, provider: FakeProvider, protocol: str) -> None:
    settings = _enable(client, provider.url, protocol)
    make = openai_events if protocol == "openai" else anthropic_events
    provider.reply = Reply(make(["写", "字\n\n", "$x^2$"]))
    events = _generate(client, settings, instruction="正式一些")
    assert _text(events) == "写字\n\n$x^2$"
    assert events[-1] == {"type": "done", "reason": "complete"}

    sent = provider.requests[0]
    assert sent.body["model"] == "m-1" and sent.body["stream"] is True and sent.body["max_tokens"] == 1000
    assert "tools" not in sent.body
    content = sent.body["messages"][-1]["content"]
    assert SECRET_TEXT in content and "正式一些" in content
    if protocol == "openai":
        assert sent.path == "/chat/completions" and sent.headers["authorization"] == f"Bearer {KEY}"
    else:
        assert sent.path == "/v1/messages" and sent.headers["x-api-key"] == KEY
        assert sent.headers["anthropic-version"] and "authorization" not in sent.headers


def test_drafts_send_only_the_request(client: TestClient, provider: FakeProvider) -> None:
    settings = _enable(client, provider.url)
    _generate(client, settings, action="draft", instruction="写一份通知")
    assert SECRET_TEXT not in json.dumps(provider.requests[0].body, ensure_ascii=False)


def test_split_characters_crlf_and_comments(client: TestClient, provider: FakeProvider) -> None:
    settings = _enable(client, provider.url)
    raw = b": keep-alive\r\n\r\n" + b"".join(openai_events(["汉字", "🙂"])).replace(b"\n", b"\r\n")
    provider.reply = Reply([raw[i : i + 7] for i in range(0, len(raw), 7)])
    assert _text(_generate(client, settings)) == "汉字🙂"


def test_reasoning_is_reported_but_not_passed_on(client: TestClient, provider: FakeProvider) -> None:
    settings = _enable(client, provider.url)
    hidden = b'data: {"choices": [{"delta": {"reasoning_content": "hidden"}}]}\n\n'
    provider.reply = Reply([hidden, hidden, *openai_events(["正文"])])
    assert [e["type"] for e in _generate(client, settings)] == ["thinking", "delta", "done"]

    provider.reply = Reply(openai_events(["\n<th", "ink>hid", "den</thi", "nk>\n\n正文", "<think>"]))
    events = _generate(client, settings)
    assert _text(events) == "正文<think>"
    provider.reply = Reply(openai_events(["<"]))
    assert _text(_generate(client, settings)) == "<"


@pytest.mark.parametrize(
    ("protocol", "finish", "reason"),
    [
        ("openai", "length", "truncated"),
        ("openai", "content_filter", "filtered"),
        ("anthropic", "max_tokens", "truncated"),
        ("anthropic", "refusal", "filtered"),
    ],
)
def test_incomplete_answers_are_marked(
    client: TestClient, provider: FakeProvider, protocol: str, finish: str, reason: str
) -> None:
    settings = _enable(client, provider.url, protocol)
    make = openai_events if protocol == "openai" else anthropic_events
    provider.reply = Reply(make(["半句"], finish))
    assert _generate(client, settings)[-1] == {"type": "done", "reason": reason}


@pytest.mark.parametrize(
    ("reply", "code"),
    [
        (error(401, {"error": {"message": f"Incorrect API key provided: {KEY}"}}), "AI_KEY_REJECTED"),
        (error(403, {"error": {"message": "no"}}), "AI_KEY_REJECTED"),
        (error(402, {"error": {"message": "Insufficient Balance"}}), "AI_NO_BALANCE"),
        (error(429, {"error": {"message": "x", "code": "insufficient_quota"}}), "AI_NO_BALANCE"),
        (error(429, {"error": {"details": {"error_code": "enforced_spend_limit_reached"}}}), "AI_NO_BALANCE"),
        (error(400, {"error": {"message": "Your credit balance is too low"}}), "AI_NO_BALANCE"),
        (error(429, {"error": {"message": "slow down"}}), "AI_RATE_LIMITED"),
        (error(404, {"error": {"message": "x", "code": "model_not_found"}}), "AI_MODEL_NOT_FOUND"),
        (error(400, {"error": {"message": "Model Not Exist"}}), "AI_MODEL_NOT_FOUND"),
        (error(404, b"<html>404</html>"), "AI_MODEL_NOT_FOUND"),
        (error(400, {"error": {"code": "context_length_exceeded"}}), "AI_TEXT_TOO_LONG"),
        (error(400, {"error": "bad"}), "AI_REQUEST_REFUSED"),
        (error(500, b""), "AI_PROVIDER_DOWN"),
        (error(529, {"type": "error", "error": {"type": "overloaded_error"}}), "AI_PROVIDER_DOWN"),
        (error(504, b"[1, 2]"), "AI_TIMEOUT"),
        (Reply(openai_events([])), "AI_EMPTY"),
        (Reply(openai_events([" \n"])), "AI_EMPTY"),
        (Reply(openai_events([], "length")), "AI_EMPTY"),
        (Reply(openai_events(["半句"], None)), "AI_STREAM_BROKEN"),
        (
            Reply([*openai_events(["半"], None), b'data: {"error": {"message": "boom"}}\n\n']),
            "AI_STREAM_BROKEN",
        ),
        (Reply([b"<html></html>"], content_type="text/html"), "AI_BAD_RESPONSE"),
        (Reply([b'{"ok": true}'], content_type="application/json"), "AI_BAD_RESPONSE"),
        (Reply([b"data: " + b"x" * 1_200_000]), "AI_BAD_RESPONSE"),
    ],
)
def test_failures_are_explained(client: TestClient, provider: FakeProvider, reply: Reply, code: str) -> None:
    settings = _enable(client, provider.url)
    provider.reply = reply
    failure = _error(client, settings)
    assert failure["code"] == code
    assert any("\u4e00" <= c <= "\u9fff" for c in failure["message"])
    assert len(provider.requests) == 1, "a failed request is not repeated"


def test_connection_cut_in_the_middle(client: TestClient, provider: FakeProvider) -> None:
    settings = _enable(client, provider.url)
    provider.reply = Reply(openai_events(["半句"], None), headers={"Content-Length": "99999"})
    events = _generate(client, settings)
    assert _text(events) == "半句" and events[-1]["code"] == "AI_STREAM_BROKEN"


def test_unreachable_provider(client: TestClient) -> None:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        settings = _enable(client, f"http://127.0.0.1:{sock.getsockname()[1]}")
        assert _error(client, settings)["code"] == "AI_UNREACHABLE"


def test_silence_and_endless_answers_time_out(
    client: TestClient, provider: FakeProvider, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _enable(client, provider.url)
    provider.reply = Reply(openai_events(["半句"], None), hang=True)
    monkeypatch.setattr(service, "IDLE_TIMEOUT_S", 0.2)
    assert _error(client, settings)["code"] == "AI_TIMEOUT"
    assert provider.abandoned.wait(5)

    monkeypatch.setattr(service, "IDLE_TIMEOUT_S", 5.0)
    monkeypatch.setattr(service, "TOTAL_TIMEOUT_S", 0.2)
    provider.reply = Reply([b": keep-alive\n\n"] * 200, delay_s=0.02)
    assert _error(client, settings)["code"] == "AI_TIMEOUT"

    monkeypatch.setattr(service, "TOTAL_TIMEOUT_S", 60.0)
    monkeypatch.setattr(service, "MAX_OUTPUT_CHARS", 5)
    provider.reply = Reply(openai_events(["一二三四"] * 9))
    events = _generate(client, settings)
    assert _text(events) == "一二三四一" and events[-1]["reason"] == "truncated"


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
def test_redirects_are_not_followed(client: TestClient, provider: FakeProvider, status: int) -> None:
    target = FakeProvider()
    try:
        settings = _enable(client, provider.url)
        provider.reply = error(status, b"", Location=f"{target.url}/v1/chat/completions")
        assert _error(client, settings)["code"] == "AI_REDIRECTED"
        assert target.requests == [] and len(provider.requests) == 1
    finally:
        target.close()


def test_limit_is_renamed_for_models_that_ask_for_it(client: TestClient, provider: FakeProvider) -> None:
    settings = _enable(client, provider.url)
    refusal = error(400, {"error": {"message": "Use 'max_completion_tokens' instead of 'max_tokens'."}})
    provider.reply = lambda r: refusal if "max_tokens" in r.body else Reply(openai_events(["好"]))
    assert _text(_generate(client, settings)) == "好"
    assert provider.requests[1].body["max_completion_tokens"] == 1000
    provider.reply = refusal
    assert _error(client, settings)["code"] == "AI_REQUEST_REFUSED"
    assert len(provider.requests) == 4


def test_system_proxy_never_sees_requests_to_this_computer(
    client: TestClient, provider: FakeProvider, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("no_proxy", "NO_PROXY"):
        monkeypatch.delenv(name, raising=False)
    for name in ("http_proxy", "HTTP_PROXY", "ALL_PROXY", "all_proxy"):
        monkeypatch.setenv(name, "http://127.0.0.1:9")
    assert _text(_generate(client, _enable(client, provider.url))) == "你好"


@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"text": "字" * 20_001}, "AI_TEXT_TOO_LONG"),
        ({"instruction": "字" * 2_001}, "AI_TEXT_TOO_LONG"),
        ({"text": " \n"}, "AI_NO_TEXT"),
        ({"action": "draft"}, "AI_NO_INSTRUCTION"),
        ({"action": "custom", "instruction": " "}, "AI_NO_INSTRUCTION"),
        ({"model": "other"}, "AI_SETTINGS_CHANGED"),
        ({"request_url": "https://api.example.com"}, "AI_SETTINGS_CHANGED"),
    ],
)
def test_requests_that_are_not_sent(
    client: TestClient, provider: FakeProvider, changes: dict[str, Any], code: str
) -> None:
    settings = _enable(client, provider.url)
    response = client.post(f"{API}/generate", json=_body(settings, **changes))
    assert response.status_code in (409, 422)
    assert response.json()["error"]["code"] == code
    assert provider.requests == []


# ---------------------------------------------------------------------------
# Secrets
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "echo",
    [
        f"bad key {KEY}",
        f"bad key {KEY.upper()}",
        "bad key sk-te***********pXy7",
        f"bad key {KEY[:9]}...",
        f"bad key ...{KEY[-7:]}",
        "bad key " + " ".join(KEY),
    ],
)
def test_echoed_key_is_hidden(client: TestClient, provider: FakeProvider, echo: str) -> None:
    settings = _enable(client, provider.url)
    for reply in (
        error(400, {"error": {"message": echo}}),
        error(500, {"message": echo}),
        Reply([f"data: {json.dumps({'error': {'message': echo}})}\n\n".encode()]),
        error(401, {"error": {"message": echo}}),
    ):
        provider.reply = reply
        shown = json.dumps(_error(client, settings), ensure_ascii=False)
        for piece in (KEY[:6], KEY[-4:], KEY[5:12]):
            assert piece.lower() not in shown.lower()


def test_logs_hold_neither_key_nor_text(
    client: TestClient,
    provider: FakeProvider,
    data_dir: Path,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    caplog.set_level(logging.DEBUG)
    settings = _enable(client, provider.url)
    _generate(client, settings, instruction="我的要求")
    provider.reply = error(500, {"error": {"message": f"{KEY} {SECRET_TEXT}"}})
    _error(client, settings)

    def broken(*_args: object) -> None:
        raise RuntimeError(f"{KEY} {SECRET_TEXT}")

    monkeypatch.setattr(service, "read_sse", broken)
    provider.reply = Reply(openai_events(["好"]))
    failure = _error(client, settings)
    assert failure["code"] == "AI_FAILED" and KEY not in json.dumps(failure)

    time.sleep(0.2)  # the log file is written by another thread
    written = "".join(p.read_text(encoding="utf-8") for p in (data_dir / "logs").iterdir())
    assert "AI writing request ended" in written
    for log in (written, caplog.text):
        for secret in (KEY, SECRET_TEXT, "我的要求", "写作助手"):
            assert secret not in log and json.dumps(secret)[1:-1] not in log


def test_openapi_has_no_example_and_marks_the_key_write_only() -> None:
    schemas = json.loads((ROOT / "docs/openapi.json").read_text(encoding="utf-8"))["components"]["schemas"]
    assert "example" not in json.dumps({k: v for k, v in schemas.items() if k.startswith("Ai")})
    assert schemas["AiSettingsRequest"]["properties"]["api_key"]["writeOnly"] is True
    assert "api_key" not in json.dumps(schemas["AiSettingsResponse"])


def test_writing_code_cannot_reach_the_machine() -> None:
    package = ROOT / "backend/inkcraft"
    for path in [*(package / "ai_writing").glob("*.py"), package / "api/routes/ai_writing.py"]:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else []
            if isinstance(node, ast.ImportFrom):
                names = [f"{node.module}.{a.name}" for a in node.names]
            assert not [
                n for n in names if n.startswith(("inkcraft.grbl", "inkcraft.machine", "inkcraft.gcode"))
            ]
            assert not (
                isinstance(node, ast.Attribute) and node.attr in ("machine", "estop", "tasks", "db")
            ), path


def test_mcp_does_not_mention_the_settings() -> None:
    for path in (ROOT / "backend/inkcraft/mcp_server").glob("*.py"):
        assert "/ai/" not in path.read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# Stopping, over real connections
# ---------------------------------------------------------------------------


@pytest.fixture
def live(tmp_path: Path) -> Iterator[httpx2.Client]:
    app = create_app(Settings(data_dir=tmp_path / "data", fonts_dir=tmp_path / "fonts", mcp_enabled=False))
    server = uvicorn.Server(uvicorn.Config(app, port=0, log_level="warning", timeout_graceful_shutdown=2))
    thread = threading.Thread(target=server.run)
    thread.start()
    deadline = time.monotonic() + 20
    while not server.started:
        assert time.monotonic() < deadline
        time.sleep(0.02)
    port = server.servers[0].sockets[0].getsockname()[1]
    with httpx2.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False, timeout=10) as c:
        yield c
    server.should_exit = True
    thread.join(20)


@pytest.mark.parametrize("silent", [False, True], ids=["while writing", "before the first word"])
def test_stopping_ends_the_request_to_the_provider(
    live: httpx2.Client, provider: FakeProvider, silent: bool
) -> None:
    settings = _enable(live, provider.url)
    provider.reply = Reply([] if silent else openai_events(["开头"], None), hang=True)
    for _ in range(service.MAX_ACTIVE + 1):  # a stopped request must not keep its slot
        provider.started.clear()
        provider.abandoned.clear()
        with live.stream("POST", f"{API}/generate", json=_body(settings)) as response:
            assert response.status_code == 200
            if not silent:
                assert json.loads(next(response.iter_lines()))["text"] == "开头"
            assert provider.started.wait(5)
        assert provider.abandoned.wait(5), "the provider is still being paid to write"
        time.sleep(0.1)


def test_other_requests_are_served_and_a_third_one_is_refused(
    live: httpx2.Client, provider: FakeProvider
) -> None:
    settings = _enable(live, provider.url)
    provider.reply = Reply(openai_events(["开头"], None), hang=True)
    with contextlib.ExitStack() as stack:
        for _ in range(service.MAX_ACTIVE):
            stream = stack.enter_context(live.stream("POST", f"{API}/generate", json=_body(settings)))
            assert stream.status_code == 200
        busy = live.post(f"{API}/generate", json=_body(settings))
        assert busy.status_code == 409 and busy.json()["error"]["code"] == "AI_BUSY"
        assert live.post("/api/v1/machine/estop").status_code == 200
