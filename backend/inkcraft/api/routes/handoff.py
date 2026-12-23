"""Layouts that an AI assistant hands to the person at the workbench."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
import uuid

from fastapi import APIRouter, Request

from inkcraft.api.responses import DeletedResponse, HandoffResponse
from inkcraft.api.schemas import CreateHandoffRequest
from inkcraft.api.state import ApiError, AppContext

router = APIRouter()


@router.get("/handoff", responses={200: {"model": HandoffResponse}})
async def get_handoff(request: Request) -> dict[str, Any]:
    """The layout waiting to be opened, for pages loaded after it was sent."""
    ctx: AppContext = request.app.state.ctx
    return {"handoff": ctx.handoff}


@router.post("/handoff", status_code=201, responses={201: {"model": HandoffResponse}})
async def create_handoff(body: CreateHandoffRequest, request: Request) -> dict[str, Any]:
    """Offer a layout to the workbench, replacing an earlier one. Never moves the machine."""
    ctx: AppContext = request.app.state.ctx
    ctx.use_layout(body.layout_id)
    layout = ctx.db.get_layout(body.layout_id)
    if layout is None:
        raise ApiError(404, "LAYOUT_NOT_FOUND", f"排版结果不存在: {body.layout_id}")
    doc = ctx.db.get_document(layout["doc_id"])
    if doc is None:
        raise ApiError(404, "DOCUMENT_NOT_FOUND", f"文档不存在: {layout['doc_id']}")
    ctx.set_handoff(
        {
            "handoff_id": f"ho_{uuid.uuid4().hex[:10]}",
            "layout_id": layout["layout_id"],
            "doc_id": layout["doc_id"],
            "document_name": doc["filename"],
            "page_count": layout["page_count"],
            "note": body.note.strip(),
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
    )
    return {"handoff": ctx.handoff}


@router.delete("/handoff/{handoff_id}", responses={200: {"model": DeletedResponse}})
async def dismiss_handoff(handoff_id: str, request: Request) -> dict[str, Any]:
    """Clear the offer once opened or ignored; a newer one stays."""
    ctx: AppContext = request.app.state.ctx
    current = ctx.handoff
    if current is None or current["handoff_id"] != handoff_id:
        return {"deleted": False}
    ctx.set_handoff(None)
    return {"deleted": True}
