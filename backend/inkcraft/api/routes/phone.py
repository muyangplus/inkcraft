"""Let phones in the local network see the progress. Managed on this computer only."""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, Request

from inkcraft.api.responses import DeletedResponse, PhonePairingResponse, PhoneStatusResponse
from inkcraft.api.state import ApiError, AppContext

router = APIRouter()

_LOOPBACK_CLIENTS = frozenset({"127.0.0.1", "::1", "::ffff:127.0.0.1"})


def _local_ctx(request: Request) -> AppContext:
    """Otherwise any machine that reaches the workbench could let phones in."""
    if request.client is None or request.client.host not in _LOOPBACK_CLIENTS:
        raise ApiError(403, "LOCAL_ONLY", "只能在运行墨迹工坊的电脑上管理手机访问")
    return request.app.state.ctx


@router.get("/phone", responses={200: {"model": PhoneStatusResponse}})
async def get_phone_status(request: Request) -> dict[str, Any]:
    return _local_ctx(request).phone.status()


@router.post("/phone/open", responses={200: {"model": PhoneStatusResponse}})
async def open_phone_access(request: Request) -> dict[str, Any]:
    """Start listening in the local network, on a port of its own."""
    ctx = _local_ctx(request)
    try:
        await asyncio.to_thread(ctx.phone.open)
    except OSError as exc:
        raise ApiError(409, "PHONE_ACCESS_FAILED", f"无法开启手机访问：{exc}") from exc
    return ctx.phone.status()


@router.post("/phone/close", responses={200: {"model": PhoneStatusResponse}})
async def close_phone_access(request: Request) -> dict[str, Any]:
    """Stop listening and forget every paired phone."""
    ctx = _local_ctx(request)
    await asyncio.to_thread(ctx.phone.close)
    return ctx.phone.status()


@router.post("/phone/pairing", responses={200: {"model": PhonePairingResponse}})
async def create_phone_pairing(request: Request) -> dict[str, Any]:
    """Links for the QR code. They work once and for a few minutes; earlier ones stop working."""
    ctx = _local_ctx(request)
    links = await asyncio.to_thread(ctx.phone.new_links)
    if links is None:
        raise ApiError(409, "PHONE_ACCESS_CLOSED", "请先开启手机访问")
    return links


@router.delete("/phone/devices/{device_id}", responses={200: {"model": DeletedResponse}})
async def remove_phone(device_id: str, request: Request) -> dict[str, Any]:
    return {"deleted": _local_ctx(request).phone.remove_device(device_id)}
