"""Adjust single variants of a character by hand.

Endpoints (mounted under `/api/v1`):
  - `GET  /glyph-template` (standard strokes, to put underneath)
  - `PUT  /writers/{writer_id}/variants/{variant_id}`
  - `POST /writers/{writer_id}/variants/{variant_id}/restore`
  - `POST /writers/{writer_id}/editable-copy`

A save changes exactly one variant. The version from before its first edit stays in the font, see
`hwfont_sdk.edits`.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
import tempfile
from typing import Any

from fastapi import APIRouter, Query, Request
import numpy as np
from pydantic import BaseModel, Field, StrictInt

from hwfont_sdk import GlyphVariant, HwFontMeta, HwFontReader
from hwfont_sdk.edits import check_strokes, edit_variant, edited_variants, restore_variant, revision
from inkcraft.api.responses import EditableCopyResponse, GlyphTemplateResponse, SavedVariantResponse
from inkcraft.api.routes.font_builder import _ensure_hwbuilder_importable
from inkcraft.api.routes.font_supplement import _busy_error, merge_into_font
from inkcraft.api.routes.glyphs import describe_variant, find_writer, flat_strokes
from inkcraft.api.state import ApiError, AppContext
from inkcraft.writers.supplement import is_demo_writer

router = APIRouter()

_WAIT_S = 5.0  # for another short save; merging scans takes longer


class SaveVariantRequest(BaseModel):
    strokes: list[list[StrictInt]] = Field(description="每笔为 [x0, y0, x1, y1, ...]，坐标 0..1000，按笔顺排列")
    base_revision: str = Field(description="打开编辑时该异形的 revision，用来发现别处的改动")


class RestoreVariantRequest(BaseModel):
    base_revision: str


@router.get("/glyph-template", responses={200: {"model": GlyphTemplateResponse}})
async def get_glyph_template(request: Request, char: str = Query(..., min_length=1, max_length=2)) -> dict[str, Any]:
    ctx: AppContext = request.app.state.ctx
    _ensure_hwbuilder_importable(Path(ctx.settings.ROOT_DIR))
    from hwbuilder.autofill import find_template
    from hwbuilder.stroke_data import is_stroke_data_ready, stroke_data_path

    path = stroke_data_path(ctx.settings.DATA_DIR)
    strokes = await ctx.run_slow(find_template, char[0], path if is_stroke_data_ready(path) else None)
    return {
        "char": char[0],
        "strokes": [[int(round(v)) for v in np.asarray(s).reshape(-1)] for s in strokes or []],
    }


def _parse(flat: list[list[int]]) -> list[np.ndarray]:
    for i, stroke in enumerate(flat):
        if len(stroke) % 2:
            raise ValueError(f"第 {i + 1} 笔的坐标不成对")
        if any(not 0 <= v <= 1000 for v in stroke):  # before numpy, which cannot hold every integer
            raise ValueError(f"第 {i + 1} 笔有点超出字框（坐标应在 0 到 1000 之间）")
    return [np.array(stroke, dtype=np.int64).reshape(-1, 2) for stroke in flat]


def _find_variant(reader: HwFontReader, variant_id: int) -> tuple[str, GlyphVariant]:
    variant = reader.variant_by_id(variant_id)
    if variant is None:
        raise ApiError(404, "VARIANT_NOT_FOUND", "这个异形已不在字库里，可能刚被恢复或替换")
    return variant.char, variant


def _looks_like(ch: str, strokes: list[np.ndarray]) -> bool | None:
    """Whether the readability check recognizes `ch`; None if it cannot tell."""
    from hwbuilder.ocr_check import load_glyph_recognizer
    from hwbuilder.qc_export import qc_variant

    recognizer = load_glyph_recognizer()
    return qc_variant(ch, strokes, ocr_fn=recognizer).ocr_hit if recognizer is not None else None


def _replace_variant(
    ctx: AppContext,
    writer_id: str,
    variant_id: int,
    base_revision: str,
    change: Callable[[HwFontReader, GlyphVariant, Path], HwFontMeta | None],
) -> tuple[str, GlyphVariant]:
    """Let `change` write a new version of the font and install it, unless somebody else was faster."""
    if not ctx.supplements.busy.acquire(timeout=_WAIT_S):
        raise _busy_error()
    try:
        reader = find_writer(ctx, writer_id)
        if is_demo_writer(reader.meta):
            raise ApiError(409, "DEMO_FONT", "演示字库不能直接修改，请先另存一份")
        ch, variant = _find_variant(reader, variant_id)
        if revision(variant.source, [s.pts for s in variant.strokes]) != base_revision:
            raise ApiError(409, "GLYPH_CONFLICT", f"「{ch}」的这个异形刚在别处改过，没有覆盖那次修改")
        with tempfile.TemporaryDirectory(dir=ctx.settings.DATA_DIR, prefix="glyph_edit_") as tmp:
            changed = Path(tmp) / "changed.hwfont"
            if change(reader, variant, changed) is not None:
                ctx.writers.replace_file(writer_id, changed)
                ctx.announce_writer_update(writer_id)
        return _find_variant(find_writer(ctx, writer_id), variant_id)
    finally:
        ctx.supplements.busy.release()


def _describe(ctx: AppContext, writer_id: str, ch: str, variant: GlyphVariant) -> dict[str, Any]:
    edited = edited_variants(find_writer(ctx, writer_id).path)
    return {"writer_id": writer_id, "char": ch, "variant": describe_variant(variant, edited)}


@router.put("/writers/{writer_id}/variants/{variant_id}", responses={200: {"model": SavedVariantResponse}})
async def save_variant(writer_id: str, variant_id: int, body: SaveVariantRequest, request: Request) -> dict[str, Any]:
    ctx: AppContext = request.app.state.ctx
    _ensure_hwbuilder_importable(Path(ctx.settings.ROOT_DIR))

    def _change(reader: HwFontReader, variant: GlyphVariant, out: Path) -> HwFontMeta | None:
        strokes = _parse(body.strokes)
        check_strokes(strokes, allow=[s.pts for s in variant.strokes])
        if body.strokes == flat_strokes(variant.strokes):
            return None
        return edit_variant(reader.path, out, variant_id, strokes)

    def _save() -> dict[str, Any]:
        try:
            ch, variant = _replace_variant(ctx, writer_id, variant_id, body.base_revision, _change)
        except ValueError as exc:
            raise ApiError(422, "INVALID_STROKES", str(exc)) from exc
        return {
            **_describe(ctx, writer_id, ch, variant),
            "recognized": _looks_like(ch, [s.pts for s in variant.strokes]),
        }

    return await ctx.run_slow(_save)


@router.post(
    "/writers/{writer_id}/variants/{variant_id}/restore", responses={200: {"model": SavedVariantResponse}}
)
async def restore_original_variant(
    writer_id: str, variant_id: int, body: RestoreVariantRequest, request: Request
) -> dict[str, Any]:
    """Put one variant back to how it was before its first edit."""
    ctx: AppContext = request.app.state.ctx

    def _restore() -> dict[str, Any]:
        try:
            ch, variant = _replace_variant(
                ctx, writer_id, variant_id, body.base_revision,
                lambda reader, _variant, out: restore_variant(reader.path, out, variant_id),
            )  # fmt: skip
        except KeyError as exc:
            raise ApiError(409, "NOT_EDITED", "这个异形没有修改过，不需要恢复") from exc
        return {**_describe(ctx, writer_id, ch, variant), "recognized": None}

    return await ctx.run_slow(_restore)


@router.post("/writers/{writer_id}/editable-copy", responses={200: {"model": EditableCopyResponse}})
async def make_editable_copy(writer_id: str, request: Request) -> dict[str, Any]:
    """The font to edit instead of a demo font: the copy that supplements go into, made if needed."""
    ctx: AppContext = request.app.state.ctx
    _ensure_hwbuilder_importable(Path(ctx.settings.ROOT_DIR))

    def _copy() -> dict[str, Any]:
        if not ctx.supplements.busy.acquire(timeout=_WAIT_S):
            raise _busy_error()
        try:
            source = find_writer(ctx, writer_id)
            target_id = ctx.supplements.target_writer(writer_id)
            if target_id is not None:
                if ctx.writers.active_writer_id == writer_id != target_id:
                    ctx.writers.set_active(target_id)
                return {"writer_id": target_id, "writer_name": find_writer(ctx, target_id).meta.writer_name}
            with tempfile.TemporaryDirectory(dir=ctx.settings.DATA_DIR, prefix="glyph_edit_") as tmp:
                meta, _ = merge_into_font(
                    ctx,
                    base_path=source.path,
                    base_meta=source.meta,
                    target_id=None,
                    source_writer_id=writer_id,
                    work_dir=Path(tmp),
                    char_variants={},
                    kind="copy",
                )
            return {"writer_id": meta.writer_id, "writer_name": meta.writer_name}
        finally:
            ctx.supplements.busy.release()

    return await ctx.run_slow(_copy)
