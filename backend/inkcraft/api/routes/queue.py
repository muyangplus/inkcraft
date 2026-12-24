"""Writing several layouts one after another; the operator starts each of them after changing the paper."""

from __future__ import annotations

import asyncio
from typing import Any
import uuid

from fastapi import APIRouter, Request

from inkcraft.api.job_history import STANDALONE_NAMES, record_names
from inkcraft.api.responses import QueueJobStartedResponse, QueueResponse
from inkcraft.api.routes.jobs import launch_job, new_job_id
from inkcraft.api.schemas import AddQueueItemRequest, CreateJobRequest, ReorderQueueRequest
from inkcraft.api.state import ApiError, AppContext
from inkcraft.core.write_queue import list_queue
from inkcraft.gcode.pens import layout_pens, pen_info
from inkcraft.grbl.duplex import duplex_order

router = APIRouter()

MAX_ITEMS = 50


def _items(ctx: AppContext) -> list[dict[str, Any]]:
    active = ctx.machine.get_active_job_snapshot() if ctx.machine.is_busy_with_job() else None
    return list_queue(ctx.db, active["job_id"] if active else None)


def _first_page(item: dict[str, Any]) -> int:
    pages: list[int] = item["page_indices"]
    return duplex_order(pages)[0] if item["duplex"] else pages[0]


def _described(ctx: AppContext, item: dict[str, Any]) -> dict[str, Any]:
    layout = ctx.db.get_layout(item["layout_id"])
    shown = {k: item[k] for k in ("item_id", "layout_id", "document_name", "page_indices", "duplex", "status")}
    pages_dir = ctx.layout_dir(item["layout_id"]) / "pages"
    if layout is None or any(not (pages_dir / f"{p}.page.json").is_file() for p in item["page_indices"]):
        return {**shown, "missing_count": 0, "first_pen": None, "blocker": "排版数据已不存在，请移除后重新加入"}
    pages = [layout["pages"][p] for p in item["page_indices"]]
    first_runs = layout["pages"][_first_page(item)].get("pen_runs") or []
    return {
        **shown,
        "missing_count": sum(
            m["policy"] in ("blank", "skip") for page in pages for m in page.get("missing_glyphs") or []
        ),
        "first_pen": pen_info(layout_pens(layout["config"]), first_runs[0]["pen"]) if first_runs else None,
        "blocker": None,
    }


def _queue(ctx: AppContext) -> dict[str, Any]:
    items = _items(ctx)
    following = next((i["item_id"] for i in items if i["status"] == "waiting"), None)
    return {
        "items": [_described(ctx, item) for item in items],
        "next_item_id": following,
        "keeps_zero": following is not None and _keeps_zero(ctx, items),
    }


def _keeps_zero(ctx: AppContext, items: list[dict[str, Any]]) -> bool:
    """Once the queue is under way the pen starts from the parking place, which is no paper corner."""
    return ctx.machine.work_zero == "set" and any(i["status"] != "waiting" for i in items)


def _find(ctx: AppContext, item_id: str) -> dict[str, Any]:
    item = next((i for i in _items(ctx) if i["item_id"] == item_id), None)
    if item is None:
        raise ApiError(404, "QUEUE_ITEM_NOT_FOUND", "队列中已没有这一份")
    return item


@router.get("/queue", responses={200: {"model": QueueResponse}})
async def get_queue(request: Request) -> dict[str, Any]:
    return await asyncio.to_thread(_queue, request.app.state.ctx)


@router.post("/queue", status_code=201, responses={201: {"model": QueueResponse}})
async def add_to_queue(body: AddQueueItemRequest, request: Request) -> dict[str, Any]:
    """Append a layout as it is now. Later changes to the document do not affect it."""
    ctx: AppContext = request.app.state.ctx
    ctx.use_layout(body.layout_id)
    layout = ctx.db.get_layout(body.layout_id)
    if layout is None:
        raise ApiError(404, "LAYOUT_NOT_FOUND", f"排版结果不存在: {body.layout_id}")
    pages = sorted(set(body.page_indices))
    if pages[0] < 0 or pages[-1] >= layout["page_count"]:
        raise ApiError(422, "INVALID_PAGE_INDEX", f"页码超出范围 [1, {layout['page_count']}]")
    items = _items(ctx)
    if items and all(i["status"] == "done" for i in items):
        ctx.db.delete_queue_items([i["item_id"] for i in items])  # The last round is over.
    elif len(items) >= MAX_ITEMS:
        raise ApiError(409, "QUEUE_FULL", f"队列最多 {MAX_ITEMS} 份，请先清除已写完的")
    ctx.db.add_queue_item(
        item_id=f"q_{uuid.uuid4().hex[:10]}",
        layout_id=body.layout_id,
        page_indices=pages,
        duplex=body.duplex and len(pages) > 1,
        document_name=record_names(ctx, layout).get("document_name") or STANDALONE_NAMES.get(layout["doc_id"]),
    )
    return await _changed(ctx)


@router.put("/queue/order", responses={200: {"model": QueueResponse}})
async def reorder_queue(body: ReorderQueueRequest, request: Request) -> dict[str, Any]:
    ctx: AppContext = request.app.state.ctx
    waiting = [i["item_id"] for i in _items(ctx) if i["status"] == "waiting"]
    if sorted(body.item_ids) != sorted(waiting):
        raise ApiError(409, "QUEUE_CHANGED", "队列刚刚有变化，请重新调整顺序")
    ctx.db.reorder_queue(body.item_ids)
    return await _changed(ctx)


@router.delete("/queue/done", responses={200: {"model": QueueResponse}})
async def clear_done(request: Request) -> dict[str, Any]:
    ctx: AppContext = request.app.state.ctx
    ctx.db.delete_queue_items([i["item_id"] for i in _items(ctx) if i["status"] == "done"])
    return await _changed(ctx)


@router.delete("/queue/{item_id}", responses={200: {"model": QueueResponse}})
async def remove_from_queue(item_id: str, request: Request) -> dict[str, Any]:
    """Take an item off the queue. What it has written so far stays in the history."""
    ctx: AppContext = request.app.state.ctx
    if _find(ctx, item_id)["status"] == "active":
        raise ApiError(409, "QUEUE_ITEM_ACTIVE", "这一份正在书写，请先中止作业")
    ctx.db.delete_queue_items([item_id])
    return await _changed(ctx)


@router.post("/queue/{item_id}/again", responses={200: {"model": QueueResponse}})
async def write_again(item_id: str, request: Request) -> dict[str, Any]:
    """Let an item that was written, or stopped on the way, wait to be written from its start."""
    ctx: AppContext = request.app.state.ctx
    if _find(ctx, item_id)["status"] == "active":
        raise ApiError(409, "QUEUE_ITEM_ACTIVE", "这一份正在书写，请先中止作业")
    ctx.db.set_queue_job(item_id, None)
    return await _changed(ctx)


@router.post(
    "/queue/{item_id}/start", status_code=201, responses={201: {"model": QueueJobStartedResponse}}
)
async def start_queue_item(item_id: str, request: Request) -> dict[str, Any]:
    """Start writing the next item. The operator has put in new paper and, if needed, the right pen."""
    ctx: AppContext = request.app.state.ctx
    async with ctx.queue_lock:
        items = _items(ctx)
        item = next((i for i in items if i["status"] == "waiting"), None)
        if item is None or item["item_id"] != item_id:
            raise ApiError(409, "QUEUE_CHANGED", "队列刚刚有变化，请核对下一份后再开始")
        if ctx.machine.is_busy_with_job():
            raise ApiError(409, "JOB_ACTIVE", "已有作业正在进行，请等它写完")
        job_id = new_job_id()
        started = CreateJobRequest(
            layout_id=item["layout_id"],
            page_indices=item["page_indices"],
            start_page_index=item["page_indices"][0],
            duplex=item["duplex"],
        )
        # Noted first: a short job can be over before the request is. Without a record of the job, the
        # item still counts as waiting.
        ctx.db.set_queue_job(item_id, job_id)
        result = await launch_job(ctx, started, job_id=job_id, keep_zero=_keeps_zero(ctx, items))
    ctx.event_bus.publish("queue.changed", {})
    return {**result, "page_index": _first_page(item)}


async def _changed(ctx: AppContext) -> dict[str, Any]:
    ctx.event_bus.publish("queue.changed", {})
    return await asyncio.to_thread(_queue, ctx)
