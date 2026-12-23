"""Space taken by old layouts: the automatic cleanup switch and cleaning up by hand."""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, Request

from inkcraft.api.responses import LayoutCleanupResponse, LayoutStorageResponse
from inkcraft.api.schemas import StorageSettings
from inkcraft.api.state import ApiError, AppContext

router = APIRouter()


@router.get("/storage/layouts", responses={200: {"model": LayoutStorageResponse}})
async def get_layout_storage(request: Request) -> dict[str, Any]:
    """What a cleanup would remove right now."""
    ctx: AppContext = request.app.state.ctx
    return await asyncio.to_thread(ctx.layout_cleanup.status)


@router.put("/storage/settings", responses={200: {"model": LayoutStorageResponse}})
async def put_storage_settings(body: StorageSettings, request: Request) -> dict[str, Any]:
    ctx: AppContext = request.app.state.ctx
    try:
        await asyncio.to_thread(ctx.layout_cleanup.set_enabled, body.auto_clean_layouts)
    except OSError as exc:
        raise ApiError(500, "SETTINGS_NOT_SAVED", f"设置没有保存：{exc.strerror or exc}") from exc
    return await asyncio.to_thread(ctx.layout_cleanup.status)


@router.post("/storage/layouts/clean", responses={200: {"model": LayoutCleanupResponse}})
async def clean_layouts(request: Request) -> dict[str, Any]:
    """Remove old layouts now, by the same rules as the automatic cleanup and even if that is off."""
    ctx: AppContext = request.app.state.ctx
    if ctx.machine.is_busy_with_job():
        raise ApiError(409, "JOB_ACTIVE", "书写结束后才能清理旧排版")
    result = await asyncio.to_thread(ctx.layout_cleanup.clean)
    return {
        "cleaned": result.cleaned,
        "failed": result.failed,
        "freed_bytes": result.freed_bytes,
        "interrupted": result.interrupted,
        "status": await asyncio.to_thread(ctx.layout_cleanup.status),
    }
