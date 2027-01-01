"""Writing job creation, inspection, pause, pen-change, resume, paper-ready, and abort routes."""

from __future__ import annotations

import asyncio
from typing import Any
import uuid

from fastapi import APIRouter, Query, Request

from inkcraft.api.job_history import job_name, list_history, prepare_rewrite, record_names
from inkcraft.api.responses import (
    CurrentJobResponse,
    JobControlResponse,
    JobDetail,
    JobHistoryResponse,
    JobRewriteResponse,
    JobStartedResponse,
    JobStateResponse,
    PaperReadyResponse,
)
from inkcraft.api.schemas import (
    BatchInfo,
    ComposedPage,
    CreateJobRequest,
    JobState,
    MachineProfile,
    PaperReadyRequest,
    RecoverJobRequest,
)
from inkcraft.api.state import ApiError, AppContext
from inkcraft.gcode.compiler import CompiledGcode, page_stroke_pens, select_strokes
from inkcraft.gcode.pens import group_runs, layout_pens, pen_info
from inkcraft.grbl.duplex import duplex_order, sheet_change
from inkcraft.layout.batch import record_title, two_sided_sheets_match
from inkcraft.machine.alignment import PaperAlignment

router = APIRouter()


@router.post("/jobs", status_code=201, responses={201: {"model": JobStartedResponse}})
async def create_job(
    body: CreateJobRequest,
    request: Request,
) -> dict[str, Any]:
    return await launch_job(request.app.state.ctx, body)


async def launch_job(
    ctx: AppContext, body: CreateJobRequest, *, job_id: str | None = None, keep_zero: bool = False
) -> dict[str, Any]:
    """Check, compile and start what ``body`` asks for. ``keep_zero``: see ``start_job``."""
    ctx.use_layout(body.layout_id)
    layout = ctx.db.get_layout(body.layout_id)
    if layout is None:
        raise ApiError(404, "LAYOUT_NOT_FOUND", f"排版结果不存在: {body.layout_id}")

    page_count = int(layout["page_count"])
    if page_count <= 0:
        raise ApiError(422, "EMPTY_LAYOUT", "排版结果为空，无可书写页面")

    page_indices = (
        list(dict.fromkeys(body.page_indices))
        if body.page_indices is not None and len(body.page_indices) > 0
        else list(range(page_count))
    )
    for idx in page_indices:
        if idx < 0 or idx >= page_count:
            raise ApiError(
                422,
                "INVALID_PAGE_INDEX",
                f"页码 {idx} 超出范围 [0, {page_count - 1}]",
            )

    selection = None if body.selection is None else sorted(set(body.selection))
    if selection is not None and len(page_indices) != 1:
        raise ApiError(422, "SELECTION_NEEDS_ONE_PAGE", "只写选中部分时，一次只能写一页")
    if selection is not None:
        load_selected_page(ctx, body.layout_id, page_indices[0], selection)  # Refuses strokes there are not
    # The rest is on the sheet already and only fits the zero point it was written with.
    keep_zero = keep_zero or selection is not None

    start_page_index = body.start_page_index
    duplex = body.duplex and len(page_indices) > 1
    if duplex:
        # Pages before the start are skipped in the order they were asked for, not in duplex order.
        if start_page_index in page_indices:
            page_indices = page_indices[page_indices.index(start_page_index) :]
        page_indices = duplex_order(page_indices)
        start_page_index = page_indices[0]
        batch = BatchInfo.model_validate(layout["batch"]) if layout["batch"] else None
        if batch is not None and not two_sided_sheets_match(batch, page_indices):
            raise ApiError(
                409, "DUPLEX_WITH_BATCH", "名单中有的份不是正反两面成对，双面会把不同的内容写到同一张纸上；请取消双面"
            )

    profile, alignment = ctx.machine.page_mapping()
    if duplex and alignment is not None:
        # Measured on a front. Turned over, the sheet's shift and rotation are mirrored, and a live
        # job cannot be aligned anew.
        raise ApiError(
            409, "DUPLEX_WITH_ALIGNMENT", "正面的套打对位不适用于背面，不能一起使用；请清除对位，或取消双面后分次书写"
        )
    if start_page_index not in page_indices:
        start_page_index = page_indices[0]
    zero_pen_id, shifts = await asyncio.to_thread(
        ctx.nib_compensation,
        layout,
        start_page_index,
        0,
        profile,
        machine=ctx.machine,
        auto_zero=ctx.machine.zeroes_on_start(profile, keep_zero=keep_zero),
        selection=selection,
    )
    compiled_pages = await _compile_pages(ctx, body.layout_id, page_indices, profile, alignment, shifts, selection)

    return await asyncio.to_thread(
        ctx.machine.start_job,
        job_id or new_job_id(),
        body.layout_id,
        compiled_pages,
        page_indices,
        start_page_index,
        duplex=duplex,
        selection=selection,
        keep_zero=keep_zero,
        pens=layout_pens(layout["config"]),
        history=record_names(ctx, layout),
        zero_pen_id=zero_pen_id,
    )


def new_job_id() -> str:
    return f"job_{uuid.uuid4().hex[:10]}"


async def _compile_pages(
    ctx: AppContext,
    layout_id: str,
    page_indices: list[int],
    profile: MachineProfile,
    alignment: PaperAlignment | None,
    pen_shifts: dict[int, tuple[float, float]],
    selection: list[int] | None,
) -> dict[int, CompiledGcode]:
    """Compile and strictly validate workspace bounds for every page before sending to hardware."""
    return {
        idx: await asyncio.to_thread(
            ctx.compile_layout_page,
            layout_id,
            idx,
            profile,
            validate_bounds=True,
            alignment=alignment,
            pen_shifts=pen_shifts,
            selection=selection,
        )
        for idx in page_indices
    }


def load_selected_page(
    ctx: AppContext, layout_id: str, page_index: int, selection: list[int] | None
) -> ComposedPage:
    """A stored page, reduced to ``selection`` if there is one."""
    page = ctx.load_composed_page(layout_id, page_index)
    if page is None:
        raise ApiError(404, "PAGE_NOT_FOUND", f"排版 '{layout_id}' 第 {page_index + 1} 页不存在")
    try:
        return select_strokes(page, selection)
    except ValueError as exc:
        raise ApiError(422, "INVALID_SELECTION", str(exc)) from exc


def _breakpoint_of(ctx: AppContext, row: dict[str, Any]) -> dict[str, Any] | None:
    """Next stroke an interrupted job still has to draw, or None when there is nothing to recover."""
    if row["job_state"] == JobState.COMPLETED.value:
        return None
    checkpoint = ctx.db.get_latest_checkpoint(row["job_id"])
    if checkpoint is None:
        return None  # Nothing was written: simply start again.
    page_indices: list[int] = row["page_indices"]
    page_index, stroke_index = checkpoint["page_index"], checkpoint["stroke_index"]
    if page_index not in page_indices:
        return None

    def pens_of(idx: int) -> list[int] | None:
        page = ctx.load_composed_page(row["layout_id"], idx)
        return None if page is None else page_stroke_pens(select_strokes(page, row["selection"]))

    stroke_pens = pens_of(page_index)
    if stroke_pens is None:
        return None
    if stroke_index >= len(stroke_pens):
        # The page was finished; go on with the next one.
        pos = page_indices.index(page_index) + 1
        if pos >= len(page_indices):
            return None
        page_index, stroke_index = page_indices[pos], 0
        stroke_pens = pens_of(page_index)
        if stroke_pens is None:
            return None
    elif stroke_index == 0 and page_index == page_indices[0] and row["recovered_from"] is None:
        return None

    layout = ctx.db.get_layout(row["layout_id"])
    doc = ctx.db.get_document(layout["doc_id"]) if layout else None
    batch = BatchInfo.model_validate(layout["batch"]) if layout and layout["batch"] else None
    title = record_title(batch, page_index) if batch else None
    pens = layout_pens(layout["config"]) if layout else []
    pen_runs: list[dict[str, Any]] = []
    first = 0
    for index, count in group_runs(stroke_pens):
        info = pen_info(pens, index)
        if info is not None:
            pen_runs.append({"first_stroke": first, "pen": info})
        first += count
    return {
        "job_id": row["job_id"],
        "layout_id": row["layout_id"],
        "job_state": row["job_state"],
        "document_name": job_name(doc["filename"] if doc else None, batch),
        "page_index": page_index,
        "stroke_index": stroke_index,
        "stroke_total": len(stroke_pens),
        "remaining_pages": page_indices[page_indices.index(page_index) :],
        "duplex": row["duplex"],
        "selection": row["selection"],
        "next_sheet": sheet_change(page_indices, page_index) if row["duplex"] and stroke_index == 0 else None,
        "interrupted_at": checkpoint["created_at"],
        "record_title": title,
        "aligned": row["aligned"],
        "pen": pen_info(pens, stroke_pens[stroke_index]) if stroke_index < len(stroke_pens) else None,
        "pen_runs": pen_runs,
    }


def require_same_placement(row: dict[str, Any], alignment: PaperAlignment | None) -> None:
    """The rest of a page only meets what is on the paper if both are placed the same way."""
    if row["aligned"] and alignment is None:
        raise ApiError(
            409, "ALIGNMENT_REQUIRED", "这份作业使用了纸张对位：请先重新设 0 点并对位，再从断点续写"
        )
    if not row["aligned"] and alignment is not None:
        raise ApiError(409, "ALIGNMENT_UNEXPECTED", "这份作业没有使用纸张对位：请先清除对位，再从断点续写")


@router.get("/jobs/current", responses={200: {"model": CurrentJobResponse}})
async def get_current_job(request: Request) -> dict[str, Any]:
    """The live job (to re-sync a reloaded page) or, failing that, the last interrupted one."""
    ctx: AppContext = request.app.state.ctx
    if ctx.machine.is_busy_with_job():
        return {"active": ctx.machine.get_active_job_snapshot(), "recoverable": None}
    job_id = ctx.db.get_latest_job_id()
    row = ctx.db.get_job(job_id) if job_id else None
    recoverable = await asyncio.to_thread(_breakpoint_of, ctx, row) if row else None
    return {"active": None, "recoverable": recoverable}


@router.post("/jobs/{job_id}/recover", status_code=201, responses={201: {"model": JobStartedResponse}})
async def recover_job(job_id: str, body: RecoverJobRequest, request: Request) -> dict[str, Any]:
    """Continue a job that ended early (E-Stop, alarm, power loss, restart) as a new job.

    The sheet must not have moved and the operator must have re-zeroed on its corner.
    """
    ctx: AppContext = request.app.state.ctx
    row = ctx.db.get_job(job_id)
    if row is None:
        raise ApiError(404, "JOB_NOT_FOUND", f"书写任务不存在: {job_id}")
    if ctx.machine.is_busy_with_job():
        raise ApiError(409, "JOB_ACTIVE", "已有作业正在进行，不能从断点续写")
    point = await asyncio.to_thread(_breakpoint_of, ctx, row)
    if point is None:
        raise ApiError(409, "JOB_NOT_RECOVERABLE", "该任务没有可用的断点，请重新开始书写")

    page_index = point["page_index"] if body.page_index is None else body.page_index
    if page_index not in row["page_indices"]:
        raise ApiError(422, "INVALID_PAGE_INDEX", f"页码 {page_index + 1} 不在该任务的书写范围内")
    if body.stroke_index is not None:
        stroke_index = body.stroke_index
    else:
        stroke_index = point["stroke_index"] if page_index == point["page_index"] else 0

    layout = ctx.db.get_layout(row["layout_id"])
    pages = row["page_indices"][row["page_indices"].index(page_index) :]
    profile, alignment = ctx.machine.page_mapping()
    require_same_placement(row, alignment)
    zero_pen_id, shifts = await asyncio.to_thread(
        ctx.nib_compensation, layout, page_index, stroke_index, profile, machine=ctx.machine,
        selection=row["selection"],
    )
    compiled_pages = await _compile_pages(ctx, row["layout_id"], pages, profile, alignment, shifts, row["selection"])
    if stroke_index != 0 and stroke_index not in compiled_pages[page_index].stroke_to_line:
        raise ApiError(422, "INVALID_STROKE_INDEX", f"第 {stroke_index + 1} 笔超出本页范围")

    return await asyncio.to_thread(
        ctx.machine.start_job,
        new_job_id(),
        row["layout_id"],
        compiled_pages,
        pages,
        page_index,
        recover_from_stroke=stroke_index,
        duplex=row["duplex"],
        selection=row["selection"],
        pens=layout_pens(layout["config"]) if layout else [],
        history={**record_names(ctx, ctx.db.get_layout(row["layout_id"])), "recovered_from": job_id},
        zero_pen_id=zero_pen_id,
    )


@router.get("/jobs", responses={200: {"model": JobHistoryResponse}})
async def list_jobs(
    request: Request,
    limit: int = Query(default=30, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    """Everything written so far, newest first."""
    ctx: AppContext = request.app.state.ctx
    return await asyncio.to_thread(list_history, ctx, limit=limit, offset=offset)


@router.get("/jobs/{job_id}/rewrite", responses={200: {"model": JobRewriteResponse}})
async def get_job_rewrite(job_id: str, request: Request) -> dict[str, Any]:
    """What to load into the workbench to write a past job again. Starts nothing."""
    ctx: AppContext = request.app.state.ctx
    return await asyncio.to_thread(prepare_rewrite, ctx, job_id)


@router.get("/jobs/{job_id}", responses={200: {"model": JobDetail}})
async def get_job(job_id: str, request: Request) -> dict[str, Any]:
    ctx: AppContext = request.app.state.ctx
    live = ctx.machine.get_active_job_snapshot(job_id)
    if live is not None:
        return live
    row = ctx.db.get_job(job_id)
    if row is None:
        raise ApiError(404, "JOB_NOT_FOUND", f"书写任务不存在: {job_id}")
    return {
        "job_id": row["job_id"],
        "layout_id": row["layout_id"],
        "job_state": row["job_state"],
        "page_indices": row["page_indices"],
        "duplex": row["duplex"],
        "selection": row["selection"],
        "current_page_index": row["current_page_index"],
        "progress": row["progress"],
    }


@router.post("/jobs/{job_id}/pause", responses={200: {"model": JobControlResponse}})
async def pause_job(job_id: str, request: Request) -> dict[str, Any]:
    ctx: AppContext = request.app.state.ctx
    try:
        return await asyncio.to_thread(ctx.machine.pause_job, job_id)
    except KeyError as exc:
        raise ApiError(404, "JOB_NOT_FOUND", str(exc)) from exc


@router.post("/jobs/{job_id}/resume", responses={200: {"model": JobControlResponse}})
async def resume_job(job_id: str, request: Request) -> dict[str, Any]:
    ctx: AppContext = request.app.state.ctx
    try:
        return await asyncio.to_thread(ctx.machine.resume_job, job_id)
    except KeyError as exc:
        raise ApiError(404, "JOB_NOT_FOUND", str(exc)) from exc


@router.post("/jobs/{job_id}/pen-change", responses={200: {"model": JobControlResponse}})
async def pen_change_job(job_id: str, request: Request) -> dict[str, Any]:
    ctx: AppContext = request.app.state.ctx
    try:
        return await asyncio.to_thread(ctx.machine.enter_pen_change, job_id)
    except KeyError as exc:
        raise ApiError(404, "JOB_NOT_FOUND", str(exc)) from exc


@router.post("/jobs/{job_id}/paper-ready", responses={200: {"model": PaperReadyResponse}})
async def paper_ready_job(
    job_id: str,
    body: PaperReadyRequest,
    request: Request,
) -> dict[str, Any]:
    ctx: AppContext = request.app.state.ctx
    try:
        return await asyncio.to_thread(ctx.machine.paper_ready, job_id, body.page_index)
    except KeyError as exc:
        raise ApiError(404, "JOB_NOT_FOUND", str(exc)) from exc
    except ValueError as exc:
        raise ApiError(422, "INVALID_PAGE_INDEX", str(exc)) from exc


@router.post("/jobs/{job_id}/abort", responses={200: {"model": JobStateResponse}})
async def abort_job(job_id: str, request: Request) -> dict[str, Any]:
    ctx: AppContext = request.app.state.ctx
    try:
        return await asyncio.to_thread(ctx.machine.abort_job, job_id)
    except KeyError as exc:
        raise ApiError(404, "JOB_NOT_FOUND", str(exc)) from exc
