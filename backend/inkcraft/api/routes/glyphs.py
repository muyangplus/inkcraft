"""Browse the characters of a writer's font.

Endpoints (mounted under `/api/v1`):
  - `GET /writers/{writer_id}/glyphs`

A single character with all its variants is served by `/writers/{writer_id}/glyphs/{char}`.
"""

from __future__ import annotations

from collections.abc import Collection
from typing import Any, Literal

from fastapi import APIRouter, Query, Request

from hwfont_sdk import GlyphVariant, HwFontReader
from hwfont_sdk.edits import edited_variants, revision
from inkcraft.api.responses import GlyphListResponse
from inkcraft.api.state import ApiError, AppContext

router = APIRouter()


def find_writer(ctx: AppContext, writer_id: str) -> HwFontReader:
    reader = ctx.writers.get(writer_id)
    if reader is None:
        raise ApiError(404, "WRITER_NOT_FOUND", f"未找到书写者: {writer_id}")
    return reader


def flat_strokes(strokes: Any) -> list[list[int]]:
    """Each stroke as `[x0, y0, x1, y1, ...]`."""
    return [[int(v) for v in s.pts.reshape(-1).tolist()] for s in strokes]


def describe_variant(v: GlyphVariant, edited: Collection[int]) -> dict[str, Any]:
    """`edited`: ids of the variants of this font that were adjusted by hand."""
    return {
        "variant_id": v.variant_id,
        "variant_no": v.variant_no,
        "source": v.source,
        "quality": v.quality,
        "weight": v.weight,
        "advance": v.advance,
        "bbox": list(v.bbox),
        "strokes": flat_strokes(v.strokes),
        "edited": v.variant_id in edited,
        "revision": revision(v.source, [s.pts for s in v.strokes]),
    }


@router.get("/writers/{writer_id}/glyphs", responses={200: {"model": GlyphListResponse}})
async def list_glyphs(
    writer_id: str,
    request: Request,
    show: Literal["all", "auto", "edited"] = Query(
        default="all", description="auto：只列自动生成的字；edited：只列微调过的字"
    ),
    search: str = Query(default="", max_length=200, description="只列其中包含的字；留空时不限"),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=60, ge=1, le=200),
) -> dict[str, Any]:
    reader = find_writer(request.app.state.ctx, writer_id)
    auto = reader.auto_generated()
    edited = set(edited_variants(reader.path).values())
    chars = {"all": reader.charset(), "auto": auto, "edited": edited}[show]
    wanted = {ch for ch in search if not ch.isspace()}
    found = sorted(chars & wanted if wanted else chars)
    items = []
    for ch in found[offset : offset + limit]:
        variants = reader.variants(ch)
        items.append(
            {
                "char": ch,
                "auto_generated": ch in auto,
                "edited": ch in edited,
                "variant_count": len(variants),
                "strokes": flat_strokes(variants[0].strokes) if variants else [],
            }
        )
    return {
        "writer_id": writer_id,
        "total": len(found),
        "auto_generated_total": len(auto),
        "edited_total": len(edited),
        "glyphs": items,
    }
