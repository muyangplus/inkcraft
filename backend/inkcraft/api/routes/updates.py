"""Check for updates, download them, and restart to install them."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, Query, Request

from inkcraft.api.responses import ChangelogResponse, UpdateRestartResponse, UpdateStatusResponse
from inkcraft.api.schemas import UpdateSettings
from inkcraft.api.state import ApiError, AppContext
from inkcraft.update.bundle import UpdateError
from inkcraft.update.service import check_urls

router = APIRouter()

_LOOPBACK_CLIENTS = frozenset({"127.0.0.1", "::1", "::ffff:127.0.0.1"})


def _local_ctx(request: Request) -> AppContext:
    """Updates replace the program itself, so other machines on the network may not control them."""
    if request.client is None or request.client.host not in _LOOPBACK_CLIENTS:
        raise ApiError(403, "LOCAL_ONLY", "只能在运行墨迹工坊的电脑上管理更新")
    return request.app.state.ctx


async def _run(fn: Callable[[], None]) -> None:
    try:
        await asyncio.to_thread(fn)
    except UpdateError as exc:
        raise ApiError(409, "UPDATE_FAILED", str(exc)) from exc


@router.get("/updates", responses={200: {"model": UpdateStatusResponse}})
async def get_update_status(request: Request) -> dict[str, Any]:
    ctx: AppContext = request.app.state.ctx
    return await asyncio.to_thread(ctx.updates.status)


@router.get("/updates/changelog", responses={200: {"model": ChangelogResponse}})
async def get_changelog(request: Request, since: str | None = Query(default=None, max_length=64)) -> dict[str, Any]:
    """What changed up to the running version; with ``since``, only after that version."""
    ctx: AppContext = request.app.state.ctx
    releases = await asyncio.to_thread(ctx.updates.changelog, since)
    return {"current_version": ctx.updates.current_version, "releases": releases}


@router.put("/updates/settings", responses={200: {"model": UpdateStatusResponse}})
async def put_update_settings(body: UpdateSettings, request: Request) -> dict[str, Any]:
    ctx = _local_ctx(request)
    try:
        check_urls(body)
    except UpdateError as exc:
        raise ApiError(422, "INVALID_UPDATE_SETTINGS", str(exc)) from exc
    await _run(lambda: ctx.updates.save_settings(body))
    return await asyncio.to_thread(ctx.updates.status)


@router.post("/updates/check", responses={200: {"model": UpdateStatusResponse}})
async def check_updates(request: Request) -> dict[str, Any]:
    """Ask GitHub now. Release notes of every newer version are part of the result."""
    ctx = _local_ctx(request)
    await _run(ctx.updates.check)
    return await asyncio.to_thread(ctx.updates.status)


@router.post("/updates/download", responses={200: {"model": UpdateStatusResponse}})
async def download_update(request: Request) -> dict[str, Any]:
    """Download and verify the newest version; progress arrives as ``update.status`` events."""
    ctx = _local_ctx(request)
    if ctx.machine.is_busy_with_job():
        raise ApiError(409, "JOB_ACTIVE", "书写结束后才能下载更新")
    await _run(ctx.updates.download)
    return await asyncio.to_thread(ctx.updates.status)


@router.post("/updates/install", status_code=202, responses={202: {"model": UpdateRestartResponse}})
async def install_update(request: Request) -> dict[str, Any]:
    """Exit so that the launcher installs the update and starts the new version."""
    ctx = _local_ctx(request)
    restart: Callable[[], None] | None = getattr(request.app.state, "request_restart", None)
    if restart is None:
        raise ApiError(409, "RESTART_UNAVAILABLE", "请用「启动墨迹工坊.bat」启动后再更新")
    if ctx.machine.is_busy_with_job():
        raise ApiError(409, "JOB_ACTIVE", "书写结束后才能更新")
    if ctx.machine.machine_state.value != "DISCONNECTED":
        raise ApiError(409, "MACHINE_CONNECTED", "更新会重启程序，请先断开写字机")
    if ctx.tasks.has_running():
        raise ApiError(409, "TASK_RUNNING", "后台任务完成后才能更新")
    await _run(ctx.updates.prepare_install)
    restart()
    return {"restarting": True}
