"""Generate the characters a font lacks from the handwriting it has: preview -> pick -> merge.

Endpoints (mounted under `/api/v1`):
  - `GET  /font-autofill/options` (what could be filled in)
  - `POST /font-autofill/previews` (202 Accepted background task)
  - `GET  /font-autofill/previews/{preview_id}`
  - `POST /font-autofill/previews/{preview_id}/commit` (202 Accepted background task)

The font only changes on commit. The merge, its backup and the way back are those of
`/font-supplements`.
"""

from __future__ import annotations

from pathlib import Path
import tempfile
from typing import Any, Literal

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field

from inkcraft.api.responses import (
    AutofillOptions,
    AutofillPreview,
    AutofillTaskResponse,
)
from inkcraft.api.routes.font_builder import _ensure_hwbuilder_importable
from inkcraft.api.routes.font_supplement import _busy_error, merge_into_font
from inkcraft.api.routes.glyphs import find_writer, flat_strokes
from inkcraft.api.state import ApiError, AppContext

router = APIRouter()

MAX_CHARS = 4000  # GB2312 level 1 has 3755
_EXAMPLES = 12


class AutofillRequest(BaseModel):
    writer_id: str
    chars: str = Field(description="要生成的字；空白、重复和字库已有的字会被去掉")
    ocr_check: Literal["auto", "off"] = "auto"


class AutofillCommitRequest(BaseModel):
    excluded: str = Field(default="", description="不要放进字库的字")


def _target(ctx: AppContext, writer_id: str) -> tuple[str | None, Any]:
    """The font characters go into, and the font they are based on (a demo font has no target yet)."""
    source = find_writer(ctx, writer_id)
    target_id = ctx.supplements.target_writer(writer_id)
    return target_id, (ctx.writers.get(target_id) if target_id else None) or source


@router.get("/font-autofill/options", responses={200: {"model": AutofillOptions}})
async def get_autofill_options(request: Request, writer_id: str = Query(...)) -> dict[str, Any]:
    ctx: AppContext = request.app.state.ctx
    _ensure_hwbuilder_importable(Path(ctx.settings.ROOT_DIR))
    from hwbuilder.local_runner import gb2312_level1
    from hwbuilder.ocr_check import is_ocr_available
    from hwbuilder.stroke_data import is_stroke_data_ready, stroke_data_path

    target_id, base = _target(ctx, writer_id)
    return {
        "writer_id": writer_id,
        "target_writer_id": target_id,
        "common_missing": "".join(ch for ch in gb2312_level1() if not base.has(ch)),
        "auto_generated_total": len(base.auto_generated()),
        "stroke_data_ready": is_stroke_data_ready(stroke_data_path(ctx.settings.DATA_DIR)),
        "ocr_available": is_ocr_available(),
    }


@router.post(
    "/font-autofill/previews", status_code=202, responses={202: {"model": AutofillTaskResponse}}
)
async def create_autofill_preview(body: AutofillRequest, request: Request) -> dict[str, Any]:
    ctx: AppContext = request.app.state.ctx
    _, base = _target(ctx, body.writer_id)
    asked = list(dict.fromkeys(ch for ch in body.chars if not ch.isspace() and ch.isprintable()))
    chars = [ch for ch in asked if not base.has(ch)]
    if not chars:
        raise ApiError(422, "NO_CHARS", "这些字字库里都有，不需要生成" if asked else "请至少填一个要生成的字")
    if len(chars) > MAX_CHARS:
        raise ApiError(422, "TOO_MANY_CHARS", f"一次最多生成 {MAX_CHARS} 字，现在有 {len(chars)} 字")
    if not ctx.autofill.busy.acquire(blocking=False):
        raise ApiError(409, "AUTOFILL_BUSY", "另一次生成正在进行，请等它完成")

    base_path, base_meta = base.path, base.meta

    def _run(_tid: str, report: Any) -> dict[str, Any]:
        try:
            return _generate(ctx, body, chars, base_path, base_meta, report)
        finally:
            ctx.autofill.busy.release()

    try:
        _ensure_hwbuilder_importable(Path(ctx.settings.ROOT_DIR))
        task_id = ctx.tasks.submit(
            "font_autofill", _run, initial_stage="align", initial_message="正在读取字库…"
        )
    except BaseException:
        ctx.autofill.busy.release()
        raise
    return {"task_id": task_id}


def _generate(
    ctx: AppContext, body: AutofillRequest, chars: list[str], base_path: Path, base_meta: Any, report: Any
) -> dict[str, Any]:
    from hwbuilder.autofill import fill_missing
    from hwbuilder.ocr_check import load_glyph_recognizer
    from hwbuilder.stroke_data import is_stroke_data_ready, stroke_data_path

    strokes = stroke_data_path(ctx.settings.DATA_DIR)
    recognizer = load_glyph_recognizer() if body.ocr_check == "auto" else None
    result = fill_missing(
        base_path,
        chars,
        stroke_file=strokes if is_stroke_data_ready(strokes) else None,
        ocr_fn=recognizer,
        progress=lambda stage, pct, msg: report(stage, pct, msg, None, None),
    )
    preview_id = ctx.autofill.save(
        {
            "writer_id": body.writer_id,
            "base_writer_id": base_meta.writer_id,
            "base_sha": base_meta.content_sha256,
            "training": result.training.to_dict(),
            "chars": [r.to_dict() for r in result.reports],
            "examples": result.examples,
            "ocr_checked": recognizer is not None,
            "variants": {
                ch: [{"quality": v.quality, "strokes": [s.tolist() for s in v.strokes]} for v in variants]
                for ch, variants in result.char_variants.items()
            },
        }
    )
    return {"preview_id": preview_id, "generated": len(result.char_variants)}


def _load(ctx: AppContext, preview_id: str) -> dict[str, Any]:
    preview = ctx.autofill.load(preview_id)
    if preview is None:
        raise ApiError(404, "PREVIEW_NOT_FOUND", "预览已过期，请重新生成")
    return preview


def _pick_examples(chars: list[str]) -> list[str]:
    """A few characters from simple to dense, the same ones every time."""
    if len(chars) <= _EXAMPLES:
        return chars
    step = (len(chars) - 1) / (_EXAMPLES - 1)
    return [chars[round(i * step)] for i in range(_EXAMPLES)]


@router.get("/font-autofill/previews/{preview_id}", responses={200: {"model": AutofillPreview}})
async def get_autofill_preview(
    preview_id: str,
    request: Request,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=60, ge=1, le=200),
) -> dict[str, Any]:
    ctx: AppContext = request.app.state.ctx
    preview = await ctx.run_slow(_load, ctx, preview_id)
    generated = list(preview["variants"])
    examples = []
    base = ctx.writers.get(preview["base_writer_id"])
    if base is not None:
        known = [ch for ch in preview["examples"] if base.has(ch)]
        known.sort(key=lambda ch: len(base.variants(ch)[0].strokes))
        for ch in _pick_examples(known):
            examples.append({"char": ch, "strokes": flat_strokes(base.variants(ch)[0].strokes)})
    return {
        "preview_id": preview_id,
        "writer_id": preview["writer_id"],
        "stale": base is None or base.meta.content_sha256 != preview["base_sha"],
        "training": preview["training"],
        "ocr_checked": preview["ocr_checked"],
        "generated_total": len(generated),
        "not_generated": [r for r in preview["chars"] if r["status"] != "generated"],
        "examples": examples,
        "glyphs": [
            {
                "char": ch,
                "variants": [
                    [[int(v) for point in stroke for v in point] for stroke in variant["strokes"]]
                    for variant in preview["variants"][ch]
                ],
            }
            for ch in generated[offset : offset + limit]
        ],
    }


@router.post(
    "/font-autofill/previews/{preview_id}/commit",
    status_code=202,
    responses={202: {"model": AutofillTaskResponse}},
)
async def commit_autofill_preview(
    preview_id: str, body: AutofillCommitRequest, request: Request
) -> dict[str, Any]:
    """Put the previewed characters into the font, except the excluded ones."""
    ctx: AppContext = request.app.state.ctx
    preview = await ctx.run_slow(_load, ctx, preview_id)
    target_id, base = _target(ctx, preview["writer_id"])
    if base.meta.content_sha256 != preview["base_sha"]:
        raise ApiError(409, "PREVIEW_STALE", "生成预览后字库有了改动，请重新生成预览")
    chosen = {ch: v for ch, v in preview["variants"].items() if ch not in body.excluded}
    if not chosen:
        raise ApiError(422, "NO_CHARS", "所有字都被去掉了，没有要加入的字")
    if not ctx.supplements.busy.acquire(blocking=False):
        raise _busy_error()

    base_path, base_meta = base.path, base.meta

    def _run(_tid: str, report: Any) -> dict[str, Any]:
        try:
            report("export", 20.0, "正在加入字库并核对原有字形…", None, None)
            from hwbuilder.qc_export import VariantCandidate

            ctx.autofill.root.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=ctx.autofill.root) as work_dir:
                meta, record = merge_into_font(
                    ctx,
                    base_path=base_path,
                    base_meta=base_meta,
                    target_id=target_id,
                    source_writer_id=preview["writer_id"],
                    work_dir=Path(work_dir),
                    char_variants={
                        ch: [VariantCandidate(v["strokes"], source="generated", quality=v["quality"]) for v in vs]
                        for ch, vs in chosen.items()
                    },
                    kind="autofill",
                )
            ctx.autofill.discard(preview_id)
            return {
                "added": list(chosen),
                "writer_id": meta.writer_id,
                "writer_name": meta.writer_name,
                "created_writer": target_id is None,
                "merge_id": record["merge_id"],
            }
        finally:
            ctx.supplements.busy.release()

    try:
        _ensure_hwbuilder_importable(Path(ctx.settings.ROOT_DIR))
        task_id = ctx.tasks.submit(
            "font_autofill", _run, initial_stage="export", initial_message="正在加入字库…"
        )
    except BaseException:
        ctx.supplements.busy.release()
        raise
    return {"task_id": task_id}
