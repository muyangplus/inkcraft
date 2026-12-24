"""Signatures and drawings to put on pages (`WritingRegion.drawing_id`).

Endpoints (mounted under `/api/v1`):
  - `GET    /drawings`
  - `POST   /drawings` (drawn by hand)
  - `POST   /drawings/svg` (line art from a file)
  - `PATCH  /drawings/{drawing_id}`
  - `DELETE /drawings/{drawing_id}`
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, File, Request, UploadFile
import numpy as np
from pydantic import BaseModel, Field, FiniteFloat, StringConstraints

from inkcraft.api.responses import DeletedResponse, DrawingListResponse, DrawingResponse, ImportedDrawingResponse
from inkcraft.api.state import ApiError, AppContext
from inkcraft.layout.svg_import import read_svg

router = APIRouter()

MAX_SVG_BYTES = 5 * 1024 * 1024

DrawingName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]


class CreateDrawingRequest(BaseModel):
    name: DrawingName
    strokes: list[Annotated[list[FiniteFloat], Field(min_length=2, max_length=20_000)]] = Field(
        max_length=3000, description="每笔为 [x0, y0, x1, y1, ...]，y 向下；单位不限，保存时按墨迹裁切"
    )


class RenameDrawingRequest(BaseModel):
    name: DrawingName


@router.get("/drawings", responses={200: {"model": DrawingListResponse}})
async def list_drawings(request: Request) -> dict[str, Any]:
    ctx: AppContext = request.app.state.ctx
    return {"drawings": [d.to_dict() for d in ctx.drawings.list()]}


@router.post("/drawings", responses={200: {"model": DrawingResponse}})
async def create_drawing(body: CreateDrawingRequest, request: Request) -> dict[str, Any]:
    ctx: AppContext = request.app.state.ctx
    if any(len(s) % 2 for s in body.strokes):
        raise ApiError(422, "INVALID_DRAWING", "笔画的坐标不成对")
    strokes = [np.array(s, dtype=np.float64).reshape(-1, 2) for s in body.strokes]
    try:
        drawing = await ctx.run_slow(ctx.drawings.add, body.name, "drawn", strokes)
    except ValueError as exc:
        raise ApiError(422, "INVALID_DRAWING", str(exc)) from exc
    return {"drawing": drawing.to_dict()}


@router.post("/drawings/svg", responses={200: {"model": ImportedDrawingResponse}})
async def import_svg(request: Request, file: UploadFile = File(...)) -> dict[str, Any]:
    ctx: AppContext = request.app.state.ctx
    data = await file.read(MAX_SVG_BYTES + 1)
    if len(data) > MAX_SVG_BYTES:
        raise ApiError(413, "FILE_TOO_LARGE", "SVG 文件超过 5MB 限制")
    name = Path(file.filename or "").stem.strip()[:60] or "导入的图形"

    def _import() -> dict[str, Any]:
        lines = read_svg(data)
        if not lines.strokes and lines.texts:
            raise ValueError("SVG 里只有文字，请先在绘图软件里把文字转成路径")
        drawing = ctx.drawings.add(name, "svg", lines.strokes)
        return {"drawing": drawing.to_dict(), "filled_shapes": lines.filled, "skipped_texts": lines.texts}

    try:
        return await ctx.run_slow(_import)
    except ValueError as exc:
        raise ApiError(422, "INVALID_SVG", str(exc)) from exc


@router.patch("/drawings/{drawing_id}", responses={200: {"model": DrawingResponse}})
async def rename_drawing(drawing_id: str, body: RenameDrawingRequest, request: Request) -> dict[str, Any]:
    ctx: AppContext = request.app.state.ctx
    drawing = ctx.drawings.rename(drawing_id, body.name)
    if drawing is None:
        raise ApiError(404, "DRAWING_NOT_FOUND", "这个素材已删除")
    return {"drawing": drawing.to_dict()}


@router.delete("/drawings/{drawing_id}", responses={200: {"model": DeletedResponse}})
async def delete_drawing(drawing_id: str, request: Request) -> dict[str, Any]:
    ctx: AppContext = request.app.state.ctx
    return {"deleted": ctx.drawings.delete(drawing_id)}
