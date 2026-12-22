"""Locating a printed form on the machine by two marks. Nothing here is stored on disk."""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, Request

from inkcraft.api.responses import AlignmentResponse
from inkcraft.api.schemas import AlignmentMarkRequest
from inkcraft.api.state import AppContext

router = APIRouter(prefix="/machine/alignment")


@router.get("", responses={200: {"model": AlignmentResponse}})
async def get_alignment(request: Request) -> dict[str, Any]:
    """Recorded marks, what they give, and the alignment in force."""
    ctx: AppContext = request.app.state.ctx
    return ctx.machine.alignment_snapshot()


@router.put("/marks/{index}", responses={200: {"model": AlignmentResponse}})
async def record_mark(index: int, body: AlignmentMarkRequest, request: Request) -> dict[str, Any]:
    """The pen stands on this page point now: record where that is (index 0 or 1), then lift it."""
    ctx: AppContext = request.app.state.ctx
    return await asyncio.to_thread(
        ctx.machine.record_alignment_mark,
        index,
        (body.x_mm, body.y_mm),
        body.page_width_mm,
        body.page_height_mm,
    )


@router.post("/confirm", responses={200: {"model": AlignmentResponse}})
async def confirm_alignment(request: Request) -> dict[str, Any]:
    """Use the result of the two marks until the work zero changes or it is cleared."""
    ctx: AppContext = request.app.state.ctx
    return await asyncio.to_thread(ctx.machine.confirm_alignment)


@router.delete("", responses={200: {"model": AlignmentResponse}})
async def clear_alignment(request: Request) -> dict[str, Any]:
    ctx: AppContext = request.app.state.ctx
    return await asyncio.to_thread(ctx.machine.clear_alignment)
