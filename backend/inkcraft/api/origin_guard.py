"""Reject state-changing requests and WebSockets opened by foreign web pages.

The API has no authentication and drives physical hardware. Browsers let any website send
requests to 127.0.0.1, and WebSockets are not covered by CORS at all, so the ``Origin``
header has to be checked here.
"""

from __future__ import annotations

from collections.abc import Iterable
import re

from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

LOOPBACK_ORIGIN_REGEX = r"https?://(localhost|127\.0\.0\.1|\[::1\])(:\d+)?"
_LOOPBACK_ORIGIN_RE = re.compile(LOOPBACK_ORIGIN_REGEX)
_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def is_trusted_origin(origin: str | None, host: str | None, allowed: Iterable[str] = ()) -> bool:
    """True for non-browser clients, same-origin pages, loopback pages and ``allowed``."""
    if origin is None:
        return True
    if _LOOPBACK_ORIGIN_RE.fullmatch(origin) or origin in allowed:
        return True
    scheme, sep, netloc = origin.partition("://")
    return bool(sep and host) and scheme in ("http", "https") and netloc.lower() == host.lower()


class OriginGuardMiddleware:
    """ASGI middleware covering both HTTP and WebSocket scopes."""

    def __init__(self, app: ASGIApp, allowed_origins: Iterable[str] = ()) -> None:
        self.app = app
        self.allowed_origins = frozenset(allowed_origins)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        guarded = scope["type"] == "websocket" or (
            scope["type"] == "http" and scope["method"] not in _SAFE_METHODS
        )
        if guarded:
            headers = Headers(scope=scope)
            if not is_trusted_origin(headers.get("origin"), headers.get("host"), self.allowed_origins):
                await self._reject(scope, receive, send)
                return
        await self.app(scope, receive, send)

    @staticmethod
    async def _reject(scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008, "reason": "origin not allowed"})
            return
        response = JSONResponse(
            status_code=403,
            content={
                "error": {
                    "code": "ORIGIN_NOT_ALLOWED",
                    "message": "已拒绝来自其他网站的请求",
                    "details": None,
                }
            },
        )
        await response(scope, receive, send)
