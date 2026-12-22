"""Reject requests that foreign web pages make through the user's browser.

The API has no authentication and drives physical hardware. Browsers let any website send
requests to 127.0.0.1, and WebSockets are not covered by CORS at all, so the ``Origin``
header has to be checked here.

``Host`` is checked as well: a website can point its own domain at 127.0.0.1 (DNS rebinding).
Its requests then look same-origin, and it could even read documents.
"""

from __future__ import annotations

from collections.abc import Iterable
import ipaddress
import re
from urllib.parse import urlsplit

from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

LOOPBACK_ORIGIN_REGEX = r"https?://(localhost|127\.0\.0\.1|\[::1\])(:\d+)?"
_LOOPBACK_ORIGIN_RE = re.compile(LOOPBACK_ORIGIN_REGEX)
_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
# Suffixes that public DNS never resolves, so no website can own such a name.
_PRIVATE_SUFFIXES = (".localhost", ".local", ".lan", ".internal", ".home.arpa")


def is_trusted_origin(origin: str | None, host: str | None, allowed: Iterable[str] = ()) -> bool:
    """True for non-browser clients, same-origin pages, loopback pages and ``allowed``."""
    if origin is None:
        return True
    if _LOOPBACK_ORIGIN_RE.fullmatch(origin) or origin in allowed:
        return True
    scheme, sep, netloc = origin.partition("://")
    return bool(sep and host) and scheme in ("http", "https") and netloc.lower() == host.lower()


def _hostname(netloc: str) -> str:
    try:
        return (urlsplit(f"//{netloc}").hostname or "").rstrip(".")
    except ValueError:
        return ""


def is_trusted_host(host: str | None, allowed: Iterable[str] = ()) -> bool:
    """True for addresses, local network names, and the hosts of ``allowed`` origins."""
    if host is None:
        return True  # HTTP/1.0 clients; browsers always send it
    name = _hostname(host)
    if not name:
        return False
    try:
        ipaddress.ip_address(name)
        return True
    except ValueError:
        pass
    if "." not in name or name.endswith(_PRIVATE_SUFFIXES):
        return True
    return any(name == _hostname(origin.partition("://")[2]) for origin in allowed)


class OriginGuardMiddleware:
    """ASGI middleware covering both HTTP and WebSocket scopes."""

    def __init__(self, app: ASGIApp, allowed_origins: Iterable[str] = ()) -> None:
        self.app = app
        self.allowed_origins = frozenset(allowed_origins)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        headers = Headers(scope=scope)
        host = headers.get("host")
        if not is_trusted_host(host, self.allowed_origins):
            await self._reject(
                scope,
                receive,
                send,
                "HOST_NOT_ALLOWED",
                "已拒绝用未登记的域名访问；如确需使用，请把该地址加入 INKCRAFT_ALLOWED_ORIGINS",
            )
            return
        guarded = scope["type"] == "websocket" or scope["method"] not in _SAFE_METHODS
        if guarded and not is_trusted_origin(headers.get("origin"), host, self.allowed_origins):
            await self._reject(scope, receive, send, "ORIGIN_NOT_ALLOWED", "已拒绝来自其他网站的请求")
            return
        await self.app(scope, receive, send)

    @staticmethod
    async def _reject(scope: Scope, receive: Receive, send: Send, code: str, message: str) -> None:
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008, "reason": code})
            return
        response = JSONResponse(
            status_code=403,
            content={
                "error": {
                    "code": code,
                    "message": message,
                    "details": None,
                }
            },
        )
        await response(scope, receive, send)
