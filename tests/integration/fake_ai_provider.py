"""A stand-in for language model services: both protocols over a real socket, nothing leaves the computer.

Can also be started by hand to try the workbench: ``python tests/integration/fake_ai_provider.py 8799``.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import sys
import threading
import time
from typing import Any


def openai_events(pieces: Iterable[str], finish: str | None = "stop") -> list[bytes]:
    out = [_sse({"choices": [{"index": 0, "delta": {"role": "assistant", "content": ""}}]})]
    out += [_sse({"choices": [{"index": 0, "delta": {"content": p}}]}) for p in pieces]
    if finish:
        out.append(_sse({"choices": [{"index": 0, "delta": {}, "finish_reason": finish}]}))
        out.append(b"data: [DONE]\n\n")
    return out


def anthropic_events(pieces: Iterable[str], stop: str | None = "end_turn") -> list[bytes]:
    out = [
        _named({"type": "message_start", "message": {"id": "msg_1", "content": []}}),
        _named({"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}}),
        _named({"type": "ping"}),
    ]
    out += [
        _named({"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": p}})
        for p in pieces
    ]
    if stop:
        out.append(_named({"type": "content_block_stop", "index": 0}))
        out.append(_named({"type": "message_delta", "delta": {"stop_reason": stop}}))
        out.append(_named({"type": "message_stop"}))
    return out


def _sse(data: dict[str, Any]) -> bytes:
    return f"data: {json.dumps(data, ensure_ascii=False)}\n\n".encode()


def _named(data: dict[str, Any]) -> bytes:
    return f"event: {data['type']}\n".encode() + _sse(data)


@dataclass
class Reply:
    chunks: list[bytes] = field(default_factory=list)
    status: int = 200
    headers: dict[str, str] = field(default_factory=dict)
    content_type: str = "text/event-stream"
    delay_s: float = 0.0
    # Keep the connection open and silent after the last chunk until the client leaves
    hang: bool = False


def error(status: int, body: Any, **headers: str) -> Reply:
    raw = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
    return Reply([raw], status=status, headers=headers, content_type="application/json")


@dataclass
class Received:
    path: str
    headers: dict[str, str]
    body: dict[str, Any]


class FakeProvider:
    """``reply`` is what the next requests get: a ``Reply``, or a function of the request."""

    def __init__(self, port: int = 0) -> None:
        self.reply: Reply | Callable[[Received], Reply] = Reply(openai_events(["你好"]))
        self.requests: list[Received] = []
        self.started = threading.Event()
        # Set when the client closed the connection before the answer was complete
        self.abandoned = threading.Event()
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                raw = self.rfile.read(int(self.headers.get("content-length", 0)))
                received = Received(
                    self.path, {k.lower(): v for k, v in self.headers.items()}, json.loads(raw)
                )
                owner.requests.append(received)
                reply = owner.reply(received) if callable(owner.reply) else owner.reply
                self.send_response(reply.status)
                self.send_header("Content-Type", reply.content_type)
                for name, value in reply.headers.items():
                    self.send_header(name, value)
                self.end_headers()
                try:
                    for chunk in reply.chunks:
                        self.wfile.write(chunk)
                        self.wfile.flush()
                        owner.started.set()
                        time.sleep(reply.delay_s)
                    owner.started.set()
                    if reply.hang:
                        self.connection.settimeout(20)
                        if self.connection.recv(1) == b"":
                            owner.abandoned.set()
                except OSError:
                    owner.abandoned.set()

            do_GET = do_POST

            def log_message(self, *_args: object) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        self.server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(
            target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True
        ).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


def _demo_reply(received: Received) -> Reply:
    asked = json.dumps(received.body["messages"], ensure_ascii=False)
    if received.body["model"] == "missing":
        return error(404, {"error": {"message": "model does not exist", "code": "model_not_found"}})
    if "起草" in asked:
        text = (
            "# 观察笔记\n\n今天记录了单摆的周期，摆长与周期满足 $T = 2\\pi\\sqrt{\\frac{l}{g}}$。\n\n"
            + "".join(f"第 {i} 次测量的结果与前一次接近，读数稳定。" for i in range(1, 25))
        )
    else:
        text = "这是<b>改写</b>后的一句话，意思不变。"
    pieces = [text[i : i + 6] for i in range(0, len(text), 6)]
    events = anthropic_events(pieces) if received.path.endswith("/messages") else openai_events(pieces)
    return Reply(events, delay_s=0.06)


if __name__ == "__main__":
    demo = FakeProvider(int(sys.argv[1]) if len(sys.argv) > 1 else 8799)
    demo.reply = _demo_reply
    print(demo.url, flush=True)
    threading.Event().wait()
