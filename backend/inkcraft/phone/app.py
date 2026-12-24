"""The small web app that phones reach.

It is an application of its own on a port of its own, so that nothing else of the API is within
reach of the network: there is no request that starts, resumes or moves anything.
"""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
import re
from typing import TYPE_CHECKING, Any

from starlette.applications import Starlette
from starlette.datastructures import Headers, MutableHeaders
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Route
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from inkcraft.api.schemas import BatchInfo
from inkcraft.grbl.controller_types import MachineStateError
from inkcraft.layout.batch import record_title
from inkcraft.phone.network import is_address_host, is_lan_client
from inkcraft.phone.pairing import Device, Pairing, PairingError

if TYPE_CHECKING:
    from inkcraft.api.state import AppContext

logger = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).parent / "static"
_FILES = {
    "/": ("index.html", "text/html"),
    "/phone.css": ("phone.css", "text/css"),
    "/phone.js": ("phone.js", "text/javascript"),
}
_MAX_BODY = 1024
_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src data:; "
        "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
    ),
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
}


def _error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message}}, status_code=status)


class _LanOnly:
    """Refuse requests from the internet or under a website's name, and set the security headers."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message).update(_HEADERS)
            await send(message)

        client = scope.get("client")
        app = self.app
        if client is None or not is_lan_client(client[0]) or not is_address_host(Headers(scope=scope).get("host")):
            app = _error(403, "LAN_ONLY", "只能在同一局域网内用 IP 地址打开")
        await app(scope, receive, send_with_headers)


def _token(request: Request) -> str:
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    return token if scheme == "Bearer" else ""


async def _read_json(request: Request) -> dict[str, Any]:
    """The body as an object; anything else, or more than a short message, counts as empty."""
    raw = b""
    async for chunk in request.stream():
        raw += chunk
        if len(raw) > _MAX_BODY:
            return {}
    try:
        body = json.loads(raw)
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}


def device_name(user_agent: str) -> str:
    """How the workbench calls a phone. Browsers tell the model of an Android phone at most."""
    if "iPhone" in user_agent:
        return "iPhone"
    if "iPad" in user_agent:
        return "iPad"
    if "HarmonyOS" in user_agent or "OpenHarmony" in user_agent:
        return "鸿蒙手机"
    if match := re.search(r"Android [^;)]*; ([^;)]+)", user_agent):
        model = match[1].split(" Build/")[0].strip()
        if len(model) > 1:  # Chrome reports "K" for every phone
            return model[:40]
    return "安卓手机" if "Android" in user_agent else "其他设备"


class _JobNames:
    """Document and name list of a job. They never change, and this is asked for every second."""

    def __init__(self, ctx: AppContext) -> None:
        self._ctx = ctx
        self._known: tuple[str, str | None, BatchInfo | None] | None = None

    def of(self, job_id: str) -> tuple[str | None, BatchInfo | None]:
        known = self._known
        if known is None or known[0] != job_id:
            row = self._ctx.db.get_job_history_row(job_id)
            if row is None:
                return None, None
            batch = BatchInfo.model_validate(row["batch"]) if row["batch"] else None
            known = self._known = (job_id, row["document_name"], batch)
        return known[1], known[2]


def _state(ctx: AppContext, names: _JobNames) -> dict[str, Any]:
    status = ctx.machine.get_status_snapshot()
    job = ctx.machine.get_active_job_snapshot()
    attention = status["attention"]
    return {
        "machine_state": status["machine_state"],
        "framing_kind": status["framing_kind"],
        "mock": status["mock"],
        "attention": {k: attention[k] for k in ("id", "kind", "message")} if attention else None,
        "job": _job(job, names) if job else None,
    }


def _job(job: dict[str, Any], names: _JobNames) -> dict[str, Any]:
    name, batch = names.of(job["job_id"])
    page = job["current_page_index"]
    progress = job["progress"] or {}
    if progress.get("page_index") != page:
        progress = {}  # still that of the page before
    return {
        "job_id": job["job_id"],
        "job_state": job["job_state"],
        "document_name": name,
        "record": record_title(batch, page) if batch else None,
        "page_number": page + 1,
        "page_position": job["page_indices"].index(page) + 1,
        "page_count": len(job["page_indices"]),
        "pct": progress.get("pct", 0.0),
        "eta_s": progress.get("eta_s"),
    }


def create_phone_app(ctx: AppContext, pairing: Pairing) -> ASGIApp:
    names = _JobNames(ctx)

    def signed_in(request: Request) -> Device | None:
        return pairing.authenticate(_token(request))

    def not_paired() -> Response:
        return _error(401, "NOT_PAIRED", "这台手机没有配对或已被移除，请重新扫码")

    async def static_file(request: Request) -> Response:
        name, media_type = _FILES[request.url.path]
        return FileResponse(STATIC_DIR / name, media_type=media_type)

    async def pair(request: Request) -> Response:
        code = (await _read_json(request)).get("code")
        name = device_name(request.headers.get("user-agent", ""))
        try:
            token = pairing.pair(code if isinstance(code, str) else "", name, _token(request))
        except PairingError as exc:
            return _error(403, "PAIRING_FAILED", str(exc))
        ctx.phone.announce("paired", name)
        return JSONResponse({"token": token})

    async def state(request: Request) -> Response:
        if signed_in(request) is None:
            return not_paired()
        return JSONResponse(await asyncio.to_thread(_state, ctx, names))

    async def pause(request: Request) -> Response:
        device = signed_in(request)
        if device is None:
            return not_paired()
        job_id = (await _read_json(request)).get("job_id")
        if not isinstance(job_id, str) or not job_id:
            return _error(422, "VALIDATION_ERROR", "缺少作业编号")
        try:
            result = await asyncio.to_thread(ctx.machine.pause_job, job_id)
        except (KeyError, MachineStateError):
            return _error(409, "CANNOT_PAUSE", "现在没有正在书写的内容，不能暂停")
        ctx.phone.announce("pause", device.name)
        return JSONResponse({"machine_state": result["machine_state"]})

    async def estop(request: Request) -> Response:
        device = signed_in(request)
        if device is None:
            return not_paired()
        result = await ctx.estop()  # before anything else, which could only delay it
        ctx.phone.announce("estop", device.name)
        return JSONResponse({"machine_state": result["machine_state"]})

    async def failed(_request: Request, exc: Exception) -> Response:
        logger.error("Phone request failed", exc_info=exc)
        return _error(500, "INTERNAL_ERROR", "电脑上的程序出错了")

    app = Starlette(
        routes=[
            *(Route(path, static_file) for path in _FILES),
            Route("/api/pair", pair, methods=["POST"]),
            Route("/api/state", state),
            Route("/api/pause", pause, methods=["POST"]),
            Route("/api/estop", estop, methods=["POST"]),
        ],
        exception_handlers={Exception: failed},
    )
    return _LanOnly(app)
