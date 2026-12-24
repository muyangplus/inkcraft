"""Find the blanks of the form shown under the page, to be turned into writing regions."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Request
from PIL import Image

from inkcraft.api.responses import FormFieldsResponse
from inkcraft.api.routes.backgrounds import chars_path, load_background
from inkcraft.api.schemas import FormFieldsRequest
from inkcraft.api.state import ApiError, AppContext
from inkcraft.docparse.form_fields import CharBox, FormField, detect_form_fields, load_pdf_chars
from inkcraft.layout.vector_export import background_rect_mm

router = APIRouter()

_ONE_LINE_MM = 16.0  # cells up to this height get a single line of text


def _region(f: FormField) -> dict[str, Any]:
    """Settings that place the text the way one would write it by hand."""
    x, y, w, h = f.x_mm, f.y_mm, f.width_mm, f.height_mm
    out: dict[str, Any] = {
        "single_line": True, "align": "left", "valign": "middle",
        "lines_per_page": None, "paragraph_spacing_mm": None, "box_columns": None, "box_rows": 1,
    }
    if f.kind == "grid":
        # Rows may have gaps between them; each row of the region then includes half of both
        gap = max(0.0, f.pitch_mm - (h - (f.rows - 1) * f.pitch_mm)) if f.rows > 1 else 0.0
        y, h = max(0.0, y - gap / 2), h + gap
        out |= {"align": "center", "box_columns": f.columns, "box_rows": f.rows}
    elif f.kind == "lines":
        # The composer puts text in the upper part of its row; here it has to stand on the line
        y += 0.24 * f.pitch_mm
        out |= {"single_line": False, "valign": "top", "lines_per_page": f.rows, "paragraph_spacing_mm": 0.0}
    elif f.kind == "line":
        out["valign"] = "bottom"
    elif h > _ONE_LINE_MM:
        out |= {"single_line": False, "valign": "top"}
        x, y, w, h = x + 1.0, y + 0.8, w - 2.0, h - 0.8
    elif w <= 70.0:
        out["align"] = "center"
    else:
        x, w = x + 1.0, w - 2.0
    return out | {
        "x_mm": round(x, 2), "y_mm": round(y, 2), "width_mm": round(max(4.0, w), 2), "height_mm": round(max(3.0, h), 2)
    }


def _sheet(
    ctx: AppContext, body: FormFieldsRequest
) -> tuple[Path, tuple[float, float, float, float], list[CharBox]]:
    """Image of the form, where it lies on the page (mm), and its characters if they are known."""
    page = body.page
    if body.doc_id is not None:
        folder = ctx.doc_dir(body.doc_id)
        source = folder / "source.pdf"
        chars = load_pdf_chars(source, body.page_index) if source.is_file() else []
        return folder / "pages" / f"{body.page_index}.png", (0.0, 0.0, page.width_mm, page.height_mm), chars
    if body.background_id is None:
        raise ApiError(400, "NO_FORM", "请先选择一张空白表格")
    path, size_mm = load_background(ctx, body.background_id)
    stored = chars_path(path)
    chars = []
    if stored.is_file():
        chars = [CharBox(*c) for c in json.loads(stored.read_text(encoding="utf-8"))]
    return path, background_rect_mm(page, page.width_mm, page.height_mm, size_mm), chars


def _detect(ctx: AppContext, body: FormFieldsRequest) -> dict[str, Any]:
    path, (left, top, width, height), chars = _sheet(ctx, body)
    if not path.is_file():
        raise ApiError(404, "FORM_NOT_FOUND", "找不到这一页的底稿图片，请重新上传表格")
    with Image.open(path) as image:
        found = detect_form_fields(image, width, height, chars)
    items = []
    for f in found.fields:
        region = _region(f)
        region["x_mm"] = round(region["x_mm"] + left, 2)
        region["y_mm"] = round(region["y_mm"] + top, 2)
        # A form larger than the page, or shifted, may have blanks beyond the edge
        if (
            region["x_mm"] >= 0
            and region["y_mm"] >= 0
            and region["x_mm"] + region["width_mm"] <= body.page.width_mm + 0.5
            and region["y_mm"] + region["height_mm"] <= body.page.height_mm + 0.5
        ):
            items.append(
                {"kind": f.kind, "name": f.name, "rows": f.rows, "columns": f.columns, "region": region}
            )
    return {
        "fields": items, "skew_deg": found.skew_deg, "truncated": found.truncated, "has_text": bool(chars)
    }


@router.post("/form-fields", responses={200: {"model": FormFieldsResponse}})
async def find_form_fields(body: FormFieldsRequest, request: Request) -> dict[str, Any]:
    """Suggest writing regions for the blanks of a form. Nothing is changed."""
    ctx: AppContext = request.app.state.ctx
    return await ctx.run_slow(_detect, ctx, body)
