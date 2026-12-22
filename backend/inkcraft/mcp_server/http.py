"""Serve the MCP tools at ``/mcp`` (Streamable HTTP) inside the main application."""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterable
from contextlib import asynccontextmanager

import httpx2
from mcp.server.transport_security import TransportSecuritySettings
from starlette.types import ASGIApp

from inkcraft.mcp_server.tools import build_mcp_server

_LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "[::1]")


@asynccontextmanager
async def mcp_http_app(
    app: ASGIApp, *, allowed_origins: Iterable[str], allow_local_files: bool
) -> AsyncIterator[ASGIApp]:
    """Run the MCP endpoint over ``app``'s own REST API for as long as the context is open."""
    security = TransportSecuritySettings(
        # A Host allowlist stops DNS rebinding, where a website's own name resolves to 127.0.0.1.
        allowed_hosts=[f"{host}:*" for host in _LOOPBACK_HOSTS],
        allowed_origins=[f"http://{host}:*" for host in _LOOPBACK_HOSTS] + list(allowed_origins),
    )
    transport = httpx2.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx2.AsyncClient(transport=transport, base_url="http://127.0.0.1") as client:
        server = build_mcp_server(client, allow_local_files=allow_local_files)
        # Stateless: clients keep working after the application restarts.
        handler = server.streamable_http_app(
            stateless_http=True, json_response=True, transport_security=security
        )
        async with server.session_manager.run():
            yield handler
