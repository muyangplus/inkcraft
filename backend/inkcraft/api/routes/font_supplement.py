"""Add characters a writer's font lacks: sheet with the missing characters -> scans -> merge.

Endpoints (mounted under `/api/v1`):
  - `GET  /font-supplements` (recent sheets, and the merges that can be undone)
  - `GET  /font-supplements/missing` (what a composed layout could not write)
  - `POST /font-supplements/sheets`
  - `POST /font-supplements/sheets/{sheet_id}/scan-pages` (which page each scan shows)
  - `POST /font-supplements/sheets/{sheet_id}/scans` (202 Accepted background task)
  - `POST /font-supplements/merges/{merge_id}/restore`

The sheet PDF is served by `/font-builder/sheets/{sheet_id}/pdf`.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path
import re
import shutil
import tempfile
from typing import Any, Literal, Mapping, Sequence
import uuid

from fastapi import APIRouter, File, Form, Query, Request, UploadFile
from pydantic import BaseModel, Field

from hwfont_sdk import HwFontMeta
from inkcraft.api.responses import (
    CreateSupplementSheetResponse,
    MissingInLayoutResponse,
    RestoreSupplementResponse,
    SupplementOverview,
    SupplementScanPagesResponse,
    SupplementTaskResponse,
)
from inkcraft.api.routes.font_builder import _ensure_hwbuilder_importable, _sanitize_id, _slugify_filename
from inkcraft.api.state import ApiError, AppContext
from inkcraft.writers.supplement import EditsWouldBeLost, is_demo_writer, needs_writing

router = APIRouter()

MAX_CHARS = 600
MAX_SCAN_BYTES = 100 * 1024 * 1024


class CreateSupplementSheetRequest(BaseModel):
    writer_id: str
    chars: str = Field(description="要补写的字；空白、重复和字库已有的字会被去掉")
    repeats: int = Field(default=2, ge=1, le=3, description="每字写几遍")
    grid_color: Literal["cyan", "red"] = "cyan"


def _busy_error() -> ApiError:
    return ApiError(409, "SUPPLEMENT_BUSY", "另一次补字或恢复正在进行，请等它完成")


def _public_merge(merge: dict[str, Any]) -> dict[str, Any]:
    keys = ("merge_id", "writer_id", "writer_name", "added", "created_at", "created_writer")
    return {"kind": merge.get("kind", "scan"), **{k: merge[k] for k in keys}}


@router.get("/font-supplements", responses={200: {"model": SupplementOverview}})
async def get_supplements(request: Request) -> dict[str, Any]:
    ctx: AppContext = request.app.state.ctx
    store = ctx.supplements
    return {
        "sheets": [store.describe_sheet(r) for r in store.list_sheets()],
        "restorable": [_public_merge(m) for m in store.restorable()],
    }


@router.get("/font-supplements/missing", responses={200: {"model": MissingInLayoutResponse}})
async def get_missing_in_layout(
    request: Request,
    writer_id: str = Query(...),
    layout_id: str = Query(...),
) -> dict[str, Any]:
    """Characters the layout reported as missing and that this writer still lacks, most frequent first.

    Taken from the composed layout and not from the document text, where a formula is LaTeX source
    (`\\frac` is not four missing letters) and the text of writing regions does not appear at all.
    """
    ctx: AppContext = request.app.state.ctx
    reader = ctx.writers.get(writer_id)
    if reader is None:
        raise ApiError(404, "WRITER_NOT_FOUND", f"未找到书写者: {writer_id}")
    ctx.use_layout(layout_id)
    layout = ctx.db.get_layout(layout_id)
    if layout is None:
        raise ApiError(404, "LAYOUT_NOT_FOUND", f"排版结果不存在或仍在生成中: {layout_id}")
    counts: Counter[str] = Counter()
    sources: dict[str, dict[str, None]] = {}
    for page in layout["pages"]:
        for box in page.get("missing_glyphs", []):
            ch = box["char"]
            if ch.isspace() or reader.has(ch):
                continue
            counts[ch] += 1
            sources.setdefault(ch, {})[box["source"]] = None
    return {
        "writer_id": writer_id,
        "missing": [{"char": ch, "count": n, "sources": list(sources[ch])} for ch, n in counts.most_common()],
    }


@router.post("/font-supplements/sheets", responses={200: {"model": CreateSupplementSheetResponse}})
async def create_supplement_sheet(body: CreateSupplementSheetRequest, request: Request) -> dict[str, Any]:
    ctx: AppContext = request.app.state.ctx
    source = ctx.writers.get(body.writer_id)
    if source is None:
        raise ApiError(404, "WRITER_NOT_FOUND", f"未找到书写者: {body.writer_id}")
    target_id = ctx.supplements.target_writer(body.writer_id)
    target = (ctx.writers.get(target_id) if target_id else None) or source

    asked = list(dict.fromkeys(ch for ch in body.chars if not ch.isspace() and ch.isprintable()))
    chars = [ch for ch in asked if needs_writing(target, ch)]
    if not chars:
        message = "这些字字库里都有，不需要补写" if asked else "请至少填一个要补写的字"
        raise ApiError(422, "NO_CHARS", message)
    if len(chars) > MAX_CHARS:
        raise ApiError(422, "TOO_MANY_CHARS", f"一次最多补写 {MAX_CHARS} 字，现在有 {len(chars)} 字")

    _ensure_hwbuilder_importable(Path(ctx.settings.ROOT_DIR))
    from hwbuilder.sheet_gen import SheetConfig, generate_collection_sheets

    sheet_id = f"sht_{uuid.uuid4().hex[:10]}"
    config = SheetConfig(
        # The header font has no hanzi; the code tells printed sheets apart
        writer_name=f"Supplement {ctx.supplements.sheet_code(sheet_id)}",
        rows=8,
        cols=8,
        grid_color=body.grid_color,
        repeat_ascii=body.repeats,
        repeat_cjk=body.repeats,
    )
    manifest = await ctx.run_slow(
        generate_collection_sheets,
        chars=chars,
        out_dir=ctx.supplements.sheets_dir / sheet_id,
        config=config,
        render_previews=False,
    )
    record = ctx.supplements.add_sheet(sheet_id, source.meta, chars, body.repeats, len(manifest.pages))
    return {
        "sheet": ctx.supplements.describe_sheet(record),
        "skipped": [ch for ch in asked if ch not in chars],
    }


def _parse_pages(raw: str, count: int, page_count: int) -> list[int]:
    """Zero-based sheet page of every uploaded file; in order when `raw` is empty."""
    try:
        pages = [int(p) for p in raw.split(",")] if raw.strip() else list(range(count))
    except ValueError:
        pages = []
    if len(pages) != count or len(set(pages)) != count or any(not 0 <= p < page_count for p in pages):
        raise ApiError(422, "INVALID_PAGES", f"扫描件与页码对不上：采集表共 {page_count} 页，每页最多一张扫描件")
    return pages


@router.post(
    "/font-supplements/sheets/{sheet_id}/scan-pages",
    responses={200: {"model": SupplementScanPagesResponse}},
)
async def identify_supplement_scan_pages(
    sheet_id: str, request: Request, files: list[UploadFile] = File(...)
) -> dict[str, Any]:
    """Read the printed page IDs. A suggestion for the user to confirm: nothing is stored or merged."""
    ctx: AppContext = request.app.state.ctx
    sheet = ctx.supplements.get_sheet(_sanitize_id(sheet_id))
    if sheet is None:
        raise ApiError(404, "SHEET_NOT_FOUND", f"未找到补写表: {sheet_id}")
    _ensure_hwbuilder_importable(Path(ctx.settings.ROOT_DIR))
    from hwbuilder.segment import identify_scan_pages
    from hwbuilder.sheet_gen import SheetManifest

    manifest = SheetManifest.load(ctx.supplements.sheets_dir / sheet["sheet_id"] / "manifest.json")
    with tempfile.TemporaryDirectory(prefix="inkcraft-scans-") as tmp:
        paths: list[Path] = []
        for i, upload in enumerate(files):
            raw = await upload.read()
            if len(raw) > MAX_SCAN_BYTES:
                raise ApiError(413, "FILE_TOO_LARGE", "上传扫描图片超过 100MB 限制")
            path = Path(tmp) / f"scan_{i:03d}"
            path.write_bytes(raw)
            paths.append(path)
        return {"pages": await ctx.run_slow(identify_scan_pages, paths, manifest)}


@router.post(
    "/font-supplements/sheets/{sheet_id}/scans",
    status_code=202,
    responses={202: {"model": SupplementTaskResponse}},
)
async def merge_supplement_scans(
    sheet_id: str,
    request: Request,
    files: list[UploadFile] = File(...),
    pages: str = Form(default="", description="各文件对应的页码（从 0 起，逗号分隔）；留空时按顺序"),
    ocr_check: Literal["auto", "off"] = Form(default="auto"),
) -> dict[str, Any]:
    ctx: AppContext = request.app.state.ctx
    store = ctx.supplements
    sheet = store.get_sheet(_sanitize_id(sheet_id))
    if sheet is None:
        raise ApiError(404, "SHEET_NOT_FOUND", f"未找到补写表: {sheet_id}")
    page_of_file = _parse_pages(pages, len(files), sheet["page_count"])
    target_id = store.target_writer(sheet["writer_id"])
    base = ctx.writers.get(target_id or sheet["writer_id"])
    if base is None:
        raise ApiError(409, "WRITER_NOT_FOUND", f"书写者「{sheet['writer_name']}」已不在字库列表中，无法并入")
    if not store.busy.acquire(blocking=False):
        raise _busy_error()

    try:
        _ensure_hwbuilder_importable(Path(ctx.settings.ROOT_DIR))
        run_dir = store.sheets_dir / sheet_id / "scans"
        shutil.rmtree(run_dir, ignore_errors=True)  # of an earlier attempt with this sheet
        run_dir.mkdir(parents=True)
        scans: list[tuple[int, Path]] = []
        for page, upload in zip(page_of_file, files):
            raw = await upload.read()
            if len(raw) > MAX_SCAN_BYTES:
                raise ApiError(413, "FILE_TOO_LARGE", "上传扫描图片超过 100MB 限制")
            suffix = re.sub(r"[^.a-zA-Z0-9]", "", Path(upload.filename or "").suffix.lower())[:10] or ".png"
            path = run_dir / f"page_{page:03d}{suffix}"
            path.write_bytes(raw)
            scans.append((page, path))

        base_path, base_meta = base.path, base.meta

        def _run(_tid: str, report: Any) -> dict[str, Any]:
            try:
                return _merge(ctx, sheet, base_path, base_meta, target_id, scans, ocr_check, report)
            finally:
                store.busy.release()

        task_id = ctx.tasks.submit(
            "font_supplement", _run, initial_stage="segment", initial_message="正在读取扫描件…"
        )
    except BaseException:
        store.busy.release()
        raise
    return {"task_id": task_id}


def _merge(
    ctx: AppContext,
    sheet: dict[str, Any],
    base_path: Path,
    base_meta: HwFontMeta,
    target_id: str | None,
    scans: list[tuple[int, Path]],
    ocr_check: str,
    report: Any,
) -> dict[str, Any]:
    from hwbuilder.ocr_check import load_glyph_recognizer
    from hwbuilder.sheet_gen import SheetManifest
    from hwbuilder.stroke_data import is_stroke_data_ready, stroke_data_path
    from hwbuilder.supplement import read_supplement_scans

    store = ctx.supplements
    sheet_dir = store.sheets_dir / sheet["sheet_id"]
    strokes = stroke_data_path(ctx.settings.DATA_DIR)
    recognizer = load_glyph_recognizer() if ocr_check == "auto" else None
    result = read_supplement_scans(
        base_path,
        SheetManifest.load(sheet_dir / "manifest.json"),
        scans,
        stroke_file=strokes if is_stroke_data_ready(strokes) else None,
        ocr_fn=recognizer,
        progress=lambda stage, pct, msg: report(stage, pct, msg, None, None),
    )
    outcome: dict[str, Any] = {
        "sheet_id": sheet["sheet_id"],
        "chars": [r.to_dict() for r in result.reports],
        "added": len(result.char_variants),
        "ocr_checked": recognizer is not None,
        "writer_id": target_id or sheet["writer_id"],
        "created_writer": False,
        "merge_id": None,
    }
    if not result.char_variants:
        return outcome  # the font stays as it is

    report("export", 92.0, "正在并入字库并核对原有字形…", None, None)
    meta, record = merge_into_font(
        ctx,
        base_path=base_path,
        base_meta=base_meta,
        target_id=target_id,
        source_writer_id=sheet["writer_id"],
        work_dir=sheet_dir,
        char_variants=result.char_variants,
        sheet_id=sheet["sheet_id"],
    )
    outcome.update(writer_id=meta.writer_id, created_writer=target_id is None, merge_id=record["merge_id"])
    return outcome


def merge_into_font(
    ctx: AppContext,
    *,
    base_path: Path,
    base_meta: HwFontMeta,
    target_id: str | None,
    source_writer_id: str,
    work_dir: Path,
    char_variants: Mapping[str, Sequence[Any]],
    kind: Literal["scan", "autofill", "copy"] = "scan",
    sheet_id: str | None = None,
) -> tuple[HwFontMeta, dict[str, Any]]:
    """Merge new characters, install the result and tell the workbench.

    `target_id` is None for a demo font, which is copied instead of changed.
    """
    from hwbuilder.supplement import merge_glyphs

    changes: dict[str, Any] = {}
    name = base_path.name
    if target_id is None:
        assert is_demo_writer(base_meta)
        changes = {
            "writer_id": str(uuid.uuid4()),
            "writer_name": f"{base_meta.writer_name}（补写）",
            "builder": "hwbuilder 1.0.0 (supplement)",
        }
        name = f"{_slugify_filename(changes['writer_name'])}_{changes['writer_id'][:6]}.hwfont"
    merged_file = work_dir / name
    try:
        merge_glyphs(
            base_path, merged_file, char_variants, meta_changes=changes, auto_generated=kind == "autofill"
        )
        meta, record = ctx.supplements.commit(
            kind=kind,
            sheet_id=sheet_id,
            source_writer_id=source_writer_id,
            merged_file=merged_file,
            base_sha=base_meta.content_sha256,
            added=list(char_variants),
        )
    finally:
        merged_file.unlink(missing_ok=True)
    if target_id is None and ctx.writers.active_writer_id == source_writer_id:
        ctx.writers.set_active(meta.writer_id)
    ctx.announce_writer_update(meta.writer_id)
    return meta, record


@router.post(
    "/font-supplements/merges/{merge_id}/restore", responses={200: {"model": RestoreSupplementResponse}}
)
async def restore_before_supplement(
    merge_id: str,
    request: Request,
    discard_edits: bool = Query(default=False, description="有微调会随之丢失时，仍然恢复"),
) -> dict[str, Any]:
    """Put back the font as it was before a supplement. Only the latest one can be undone, step by step."""
    ctx: AppContext = request.app.state.ctx
    if not ctx.supplements.busy.acquire(blocking=False):
        raise _busy_error()
    try:
        merge = await ctx.run_slow(ctx.supplements.restore, merge_id, discard_edits=discard_edits)
    except EditsWouldBeLost as exc:
        raise ApiError(
            409, "EDITS_WOULD_BE_LOST", f"这些字的微调会随恢复一起丢失：{'、'.join(exc.chars)}", {"chars": exc.chars}
        ) from exc
    except KeyError as exc:
        raise ApiError(409, "NOT_RESTORABLE", "字库在这次补写之后又有改动，或备份已清理，不能恢复") from exc
    except PermissionError as exc:
        raise ApiError(409, "NOT_RESTORABLE", str(exc)) from exc
    finally:
        ctx.supplements.busy.release()
    writer_id = merge["source_writer_id"] if merge["created_writer"] else merge["writer_id"]
    ctx.announce_writer_update(writer_id)
    return {"writer_id": writer_id, "removed_writer": merge["created_writer"]}
