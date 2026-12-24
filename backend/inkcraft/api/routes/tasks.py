"""Background task status and cancelling."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request

from inkcraft.api.responses import TaskStatus
from inkcraft.api.state import ApiError, AppContext

router = APIRouter()


@router.get("/tasks/{task_id}", responses={200: {"model": TaskStatus}})
async def get_task(task_id: str, request: Request) -> dict[str, Any]:
    ctx: AppContext = request.app.state.ctx
    task = ctx.tasks.get_task(task_id)
    if task is None:
        raise ApiError(404, "TASK_NOT_FOUND", f"任务不存在: {task_id}")
    return task


@router.delete("/tasks/{task_id}", responses={200: {"model": TaskStatus}})
async def cancel_task(task_id: str, request: Request) -> dict[str, Any]:
    """Give up a layout that is no longer wanted; a finished task stays as it is."""
    ctx: AppContext = request.app.state.ctx
    try:
        ctx.tasks.cancel(task_id)
    except ValueError as exc:
        raise ApiError(409, "TASK_NOT_CANCELLABLE", str(exc)) from exc
    return await get_task(task_id, request)
