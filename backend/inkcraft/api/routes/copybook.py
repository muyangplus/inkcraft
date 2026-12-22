"""Copybooks: practice sheets with the writer's own glyphs as models.

Endpoints (mounted under `/api/v1`):
  - `POST /copybooks/preview` (one page as an image, plus page count and missing characters)
  - `POST /copybooks/pdf`
  - `POST /copybooks/layout` (the models as a layout, for the writing machine)

Nothing about a copybook is stored; every request carries its settings.
"""

from __future__ import annotations

import base64
from typing import Any
from urllib.parse import quote
import uuid

from fastapi import APIRouter, Request
from fastapi.responses import Response
from pydantic import Field

from hwfont_sdk import HwFontReader
from inkcraft.api.responses import CopybookLayoutResponse, CopybookPreviewResponse
from inkcraft.api.schemas import LayoutConfig
from inkcraft.api.state import ApiError, AppContext
from inkcraft.layout.copybook import (
    COPYBOOK_DOC_ID,
    CopybookConfig,
    CopybookPlan,
    copybook_cache_prefix,
    machine_pages,
    plan_copybook,
    render_pdf,
)

router = APIRouter()

PREVIEW_DPI = 110


class CopybookRequest(CopybookConfig):
    writer_id: str


class CopybookPreviewRequest(CopybookRequest):
    page_index: int = Field(default=0, ge=0)


class CopybookLayoutRequest(CopybookRequest):
    with_grid: bool = Field(default=False, description="连同格子的边线一起写")


def _plan(ctx: AppContext, body: CopybookRequest) -> tuple[CopybookPlan, HwFontReader]:
    reader = ctx.writers.get(body.writer_id)
    if reader is None:
        raise ApiError(404, "WRITER_NOT_FOUND", f"未找到书写者: {body.writer_id}")
    try:
        return plan_copybook(body), reader
    except ValueError as exc:
        raise ApiError(422, "INVALID_COPYBOOK", str(exc)) from exc


@router.post("/copybooks/preview", responses={200: {"model": CopybookPreviewResponse}})
async def preview_copybook(body: CopybookPreviewRequest, request: Request) -> dict[str, Any]:
    ctx: AppContext = request.app.state.ctx
    plan, reader = _plan(ctx, body)
    page_index = min(body.page_index, plan.page_count - 1)

    def _render() -> bytes:
        with render_pdf(plan, reader, only_page=page_index) as doc:
            return doc[0].get_pixmap(dpi=PREVIEW_DPI).tobytes("png")

    png = await ctx.run_slow(_render)
    return {
        "page_index": page_index,
        "page_count": plan.page_count,
        "cols": plan.cols,
        "rows": plan.rows,
        "missing": [{"char": ch, "count": n} for ch, n in plan.missing(reader)],
        "image": f"data:image/png;base64,{base64.b64encode(png).decode('ascii')}",
    }


@router.post(
    "/copybooks/pdf",
    response_class=Response,
    responses={200: {"content": {"application/pdf": {}}, "description": "A4 字帖"}},
)
async def download_copybook(body: CopybookRequest, request: Request) -> Response:
    ctx: AppContext = request.app.state.ctx
    plan, reader = _plan(ctx, body)

    def _render() -> bytes:
        with render_pdf(plan, reader) as doc:
            return doc.tobytes(garbage=3, deflate=True)

    return Response(
        content=await ctx.run_slow(_render),
        media_type="application/pdf",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote('字帖.pdf')}"},
    )


@router.post("/copybooks/layout", responses={200: {"model": CopybookLayoutResponse}})
async def create_copybook_layout(body: CopybookLayoutRequest, request: Request) -> dict[str, Any]:
    """Save the models as an ordinary layout. Framing, writing and resuming then work as for any other."""
    ctx: AppContext = request.app.state.ctx
    plan, reader = _plan(ctx, body)

    def _save() -> dict[str, Any]:
        pages = machine_pages(plan, reader, with_grid=body.with_grid)
        if not any(page.strokes for page in pages):
            raise ApiError(422, "INVALID_COPYBOOK", "字库里没有这些字，写字机没有可写的内容")
        layout_id = f"ly_{uuid.uuid4().hex[:10]}"
        return ctx.save_layout_pages(
            layout_id=layout_id,
            doc_id=COPYBOOK_DOC_ID,
            writer_id=body.writer_id,
            cache_key=copybook_cache_prefix(reader) + layout_id,
            config=LayoutConfig(),
            pages=pages,
        )

    saved = await ctx.run_slow(_save)
    return {"layout_id": saved["layout_id"], "page_count": saved["page_count"]}
