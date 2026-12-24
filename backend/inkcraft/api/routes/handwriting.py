"""Write characters on a tablet or touch screen and turn them into a font.

Endpoints (mounted under `/api/v1`):
  - `GET    /handwriting` (what was started so far)
  - `POST   /handwriting`
  - `GET    /handwriting/{session_id}`
  - `DELETE /handwriting/{session_id}` (fonts made from it stay)
  - `POST   /handwriting/{session_id}/chars` (more characters to write)
  - `GET    /handwriting/{session_id}/samples?char=`
  - `PUT    /handwriting/{session_id}/samples`
  - `POST   /handwriting/{session_id}/finish` (202 Accepted background task)

Characters are saved one by one. The font only changes on finish, by the same merge, backup and
way back as `/font-supplements`; what was written stays, so writing can go on afterwards.
"""

from __future__ import annotations

from pathlib import Path
import tempfile
from typing import Annotated, Any, Literal
import uuid

from fastapi import APIRouter, Query, Request
import numpy as np
from pydantic import BaseModel, Field

from hwfont_sdk import HwFontMeta, HwFontReader
from inkcraft.api.responses import (
    DeletedResponse,
    HandwritingListResponse,
    HandwritingSamplesResponse,
    HandwritingSessionResponse,
    HandwritingTaskResponse,
    SavedHandwritingResponse,
)
from inkcraft.api.routes.font_builder import _ensure_hwbuilder_importable, _slugify_filename
from inkcraft.api.routes.font_supplement import _busy_error, merge_into_font
from inkcraft.api.state import ApiError, AppContext
from inkcraft.writers.supplement import needs_writing

router = APIRouter()

MAX_CHARS = 4000  # GB2312 level 1 has 3755

Coordinate = Annotated[int, Field(ge=0, le=1000)]
Stroke = Annotated[list[Coordinate], Field(min_length=4, max_length=2000)]
Sample = Annotated[list[Stroke], Field(min_length=1, max_length=64)]


class CreateHandwritingRequest(BaseModel):
    writer_id: str | None = Field(default=None, description="写进这套字库；留空时新建一套")
    name: str = Field(default="", max_length=60, description="新字库的名称")
    chars: str = Field(default="", description="要写的字；空白和重复的会去掉")
    preset: Literal["quick", "standard", "common"] | None = Field(
        default=None, description="加上一组常用的字：约 80 字的最小一套、采集表的标准字表、GB2312 一级 3755 字"
    )
    repeats: int = Field(default=1, ge=1, le=3, description="每字写几遍")


class AddHandwritingCharsRequest(BaseModel):
    chars: str


class SaveHandwritingRequest(BaseModel):
    char: str = Field(min_length=1, max_length=1)
    samples: list[Sample] = Field(
        max_length=3, description="每一遍的笔画，按书写顺序；每笔为 [x0, y0, x1, y1, ...]，坐标 0..1000"
    )


def _preset_chars(ctx: AppContext, preset: str | None) -> str:
    if preset is None:
        return ""
    _ensure_hwbuilder_importable(Path(ctx.settings.ROOT_DIR))
    from hwbuilder.local_runner import gb2312_level1, preset_charset

    return "".join(gb2312_level1()) if preset == "common" else preset_charset(preset)  # type: ignore[arg-type]


def _clean(chars: str) -> list[str]:
    return list(dict.fromkeys(ch for ch in chars if not ch.isspace() and ch.isprintable()))


def _limit(chars: list[str]) -> list[str]:
    if len(chars) > MAX_CHARS:
        raise ApiError(422, "TOO_MANY_CHARS", f"一次最多录 {MAX_CHARS} 字，现在有 {len(chars)} 字")
    return chars


def _session(ctx: AppContext, session_id: str) -> dict[str, Any]:
    session = ctx.handwriting.get(session_id)
    if session is None:
        raise ApiError(404, "HANDWRITING_NOT_FOUND", "这次录字的记录已删除")
    return session


def _font(ctx: AppContext, session: dict[str, Any]) -> HwFontReader | None:
    """The font that finishing would add to; None if it makes a new one."""
    writer_id = session["writer_id"]
    if writer_id is None:
        return None
    return ctx.writers.get(ctx.supplements.target_writer(writer_id) or writer_id)


def _describe(ctx: AppContext, session: dict[str, Any]) -> dict[str, Any]:
    reader = _font(ctx, session)
    written = ctx.handwriting.written(session["session_id"])
    return {
        **session,
        "writer_id": reader.meta.writer_id if reader is not None else None,
        "writer_name": reader.meta.writer_name if reader is not None else None,
        "written": written,
        "in_font": [ch for ch in session["chars"] if reader is not None and not needs_writing(reader, ch)],
        "baseline_y": reader.meta.baseline_y if reader is not None else HwFontMeta(writer_name="").baseline_y,
    }


@router.get("/handwriting", responses={200: {"model": HandwritingListResponse}})
async def list_handwriting(request: Request) -> dict[str, Any]:
    ctx: AppContext = request.app.state.ctx

    def _list() -> list[dict[str, Any]]:
        out = []
        for session in ctx.handwriting.list():
            full = _describe(ctx, session)
            summary = {k: full[k] for k in ("session_id", "name", "writer_id", "writer_name", "created_at")}
            out.append({**summary, "char_count": len(full["chars"]), "written_count": len(full["written"])})
        return out

    return {"sessions": await ctx.run_slow(_list)}


@router.post("/handwriting", responses={200: {"model": HandwritingSessionResponse}})
async def start_handwriting(body: CreateHandwritingRequest, request: Request) -> dict[str, Any]:
    ctx: AppContext = request.app.state.ctx
    name = body.name.strip()
    reader = None
    if body.writer_id is not None:
        reader = _font(ctx, {"writer_id": body.writer_id})
        if reader is None:
            raise ApiError(404, "WRITER_NOT_FOUND", f"未找到书写者: {body.writer_id}")
        name = reader.meta.writer_name
    elif not name:
        raise ApiError(422, "NAME_REQUIRED", "请给新字库起个名称")
    asked = _clean(body.chars + _preset_chars(ctx, body.preset))
    chars = [ch for ch in asked if reader is None or needs_writing(reader, ch)]
    if not chars:
        raise ApiError(422, "NO_CHARS", "这些字字库里都有，不需要再写" if asked else "请至少填一个要写的字")
    session = ctx.handwriting.create(
        name=name, writer_id=body.writer_id, chars=_limit(chars), repeats=body.repeats
    )
    return {"session": _describe(ctx, session)}


@router.get("/handwriting/{session_id}", responses={200: {"model": HandwritingSessionResponse}})
async def get_handwriting(session_id: str, request: Request) -> dict[str, Any]:
    ctx: AppContext = request.app.state.ctx
    return {"session": await ctx.run_slow(_describe, ctx, _session(ctx, session_id))}


@router.delete("/handwriting/{session_id}", responses={200: {"model": DeletedResponse}})
async def delete_handwriting(session_id: str, request: Request) -> dict[str, Any]:
    ctx: AppContext = request.app.state.ctx
    return {"deleted": await ctx.run_slow(ctx.handwriting.delete, session_id)}


@router.post("/handwriting/{session_id}/chars", responses={200: {"model": HandwritingSessionResponse}})
async def add_handwriting_chars(
    session_id: str, body: AddHandwritingCharsRequest, request: Request
) -> dict[str, Any]:
    ctx: AppContext = request.app.state.ctx
    session = _session(ctx, session_id)
    reader = _font(ctx, session)
    new = [
        ch
        for ch in _clean(body.chars)
        if ch not in session["chars"] and (reader is None or needs_writing(reader, ch))
    ]
    if not new:
        raise ApiError(422, "NO_CHARS", "没有要加的字：都已在列表或字库里")
    session = ctx.handwriting.update(session_id, chars=_limit([*session["chars"], *new]))
    return {"session": await ctx.run_slow(_describe, ctx, session)}


@router.get("/handwriting/{session_id}/samples", responses={200: {"model": HandwritingSamplesResponse}})
async def get_handwriting_samples(
    session_id: str, request: Request, char: str = Query(..., min_length=1, max_length=1)
) -> dict[str, Any]:
    ctx: AppContext = request.app.state.ctx
    _session(ctx, session_id)
    return {"char": char, "samples": ctx.handwriting.samples(session_id, char)}


@router.put("/handwriting/{session_id}/samples", responses={200: {"model": SavedHandwritingResponse}})
async def save_handwriting_samples(
    session_id: str, body: SaveHandwritingRequest, request: Request
) -> dict[str, Any]:
    ctx: AppContext = request.app.state.ctx
    if body.char not in _session(ctx, session_id)["chars"]:
        raise ApiError(422, "CHAR_NOT_LISTED", f"「{body.char}」不在这次要写的字里")
    if any(len(stroke) % 2 for sample in body.samples for stroke in sample):
        raise ApiError(422, "INVALID_STROKES", "笔画的坐标不成对")
    _ensure_hwbuilder_importable(Path(ctx.settings.ROOT_DIR))

    def _save() -> dict[str, Any]:
        from hwbuilder.handwriting import problem_with
        from hwbuilder.ocr_check import load_glyph_recognizer
        from hwbuilder.qc_export import qc_variant

        try:
            ctx.handwriting.save(session_id, body.char, body.samples)
        except KeyError as exc:
            raise ApiError(404, "HANDWRITING_NOT_FOUND", "这次录字的记录已删除") from exc
        recognizer = load_glyph_recognizer()
        checks = []
        for sample in body.samples:
            strokes = _arrays(sample)
            hit = qc_variant(body.char, strokes, ocr_fn=recognizer).ocr_hit if recognizer is not None else None
            checks.append({"problem": problem_with(body.char, strokes), "recognized": hit})
        return {"char": body.char, "checks": checks}

    return await ctx.run_slow(_save)


def _arrays(sample: list[list[int]]) -> list[np.ndarray]:
    return [np.array(stroke, dtype=np.float64).reshape(-1, 2) for stroke in sample]


@router.post(
    "/handwriting/{session_id}/finish", status_code=202, responses={202: {"model": HandwritingTaskResponse}}
)
async def finish_handwriting(session_id: str, request: Request) -> dict[str, Any]:
    """Put everything written so far into the font. Characters it has by now are left alone."""
    ctx: AppContext = request.app.state.ctx
    session = _session(ctx, session_id)
    written = await ctx.run_slow(ctx.handwriting.written, session_id)
    chars = [ch for ch in session["chars"] if ch in written]
    if not chars:
        raise ApiError(422, "NOTHING_WRITTEN", "还没有写任何字")
    if not ctx.supplements.busy.acquire(blocking=False):
        raise _busy_error()

    def _run(_tid: str, report: Any) -> dict[str, Any]:
        try:
            return _finish(ctx, session_id, chars, report)
        finally:
            ctx.supplements.busy.release()

    try:
        _ensure_hwbuilder_importable(Path(ctx.settings.ROOT_DIR))
        task_id = ctx.tasks.submit("font_supplement", _run, initial_stage="qc", initial_message="正在整理笔画…")
    except BaseException:
        ctx.supplements.busy.release()
        raise
    return {"task_id": task_id}


def _finish(ctx: AppContext, session_id: str, chars: list[str], report: Any) -> dict[str, Any]:
    from hwbuilder.handwriting import read_handwriting, write_font

    session = ctx.handwriting.get(session_id)
    if session is None:
        raise RuntimeError("这次录字的记录已删除")
    # A deleted font is made anew: everything written is still here
    font = _font(ctx, session)
    written = {
        ch: [_arrays(sample) for sample in samples]
        for ch in chars
        if (samples := ctx.handwriting.samples(session_id, ch))
    }
    result = read_handwriting(
        written,
        font.path if font is not None else None,
        progress=lambda stage, pct, msg: report(stage, pct, msg, None, None),
    )
    outcome: dict[str, Any] = {
        "chars": [r.to_dict() for r in result.reports],
        "added": len(result.char_variants),
        "writer_id": font.meta.writer_id if font is not None else None,
        "writer_name": font.meta.writer_name if font is not None else None,
        "created_writer": False,
    }
    if not result.char_variants:
        return outcome

    report("export", 90.0, "正在写入字库…", None, None)
    with tempfile.TemporaryDirectory(dir=ctx.settings.DATA_DIR, prefix="handwriting_") as tmp:
        if font is not None:
            source_id = font.meta.writer_id
            target_id = ctx.supplements.target_writer(source_id)
            meta, _ = merge_into_font(
                ctx,
                base_path=font.path,
                base_meta=font.meta,
                target_id=target_id,
                source_writer_id=source_id,
                work_dir=Path(tmp),
                char_variants=result.char_variants,
            )
            outcome["created_writer"] = target_id is None
        else:
            name = ctx.writers.unused_name(session["name"])
            made = HwFontMeta(
                writer_id=str(uuid.uuid4()),
                writer_name=name,
                writer_alias="手写板录入",
                style_tags=["手写板"],
                builder="hwbuilder 1.0.0 (tablet)",
                license=f"Authorized personal handwriting font of {name}",
            )
            hanzi = [ch for ch in result.char_variants if "\u4e00" <= ch <= "\u9fff"]
            made.preview_char = "永" if "永" in result.char_variants else [*hanzi, *result.char_variants][0]
            path = write_font(Path(tmp) / f"{_slugify_filename(name)}.hwfont", made, result.char_variants)
            meta = ctx.writers.import_file(path, path.name)
            ctx.writers.set_active(meta.writer_id)
            outcome["created_writer"] = True
    try:
        ctx.handwriting.update(session_id, writer_id=meta.writer_id)
    except KeyError:
        pass  # deleted meanwhile; the font is complete without it
    outcome.update(writer_id=meta.writer_id, writer_name=meta.writer_name)
    return outcome
