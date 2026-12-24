"""Layout composition, default config, JSON/Float32 path streaming, and G-code download routes."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
import json
from pathlib import Path
from typing import Any, Literal
import uuid

from fastapi import APIRouter, File, Form, Path as PathParam, Query, Request, UploadFile
from fastapi.responses import JSONResponse, PlainTextResponse, Response

from hwfont_sdk.reader import HwFontReader
from inkcraft.api.downloads import attachment_header
from inkcraft.api.job_history import REGIONS_ONLY_DOC_ID, REGIONS_ONLY_NAME, REGIONS_ONLY_SHA
from inkcraft.api.responses import (
    DeletedResponse,
    LayoutDefaultsResponse,
    LayoutDetail,
    LayoutPresetResponse,
    LayoutPresetsResponse,
    LayoutTaskResponse,
    MathPreviewResponse,
    PagePathsJson,
    RosterResponse,
)
from inkcraft.api.routes.backgrounds import load_background
from inkcraft.api.schemas import (
    BatchInfo,
    ChartConfig,
    ComposedPage,
    CreateBatchLayoutRequest,
    CreateLayoutRequest,
    FormulaConfig,
    LayoutConfig,
    LayoutPreset,
    MarginsMM,
    MathPreviewRequest,
    OptimizeConfig,
    OverlayConfig,
    PageConfig,
    PageRuleOverride,
    PageRulesConfig,
    PerturbConfig,
    RuledConfig,
    TextConfig,
)
from inkcraft.api.state import ApiError, AppContext
from inkcraft.docparse.docir import DocIR
from inkcraft.gcode.pens import layout_pens
from inkcraft.layout.compose.rules import ComposeProgressCB
from inkcraft.layout.vector_export import Underlay, background_rect_mm, export_pdf, export_svg

router = APIRouter()

MAX_ROSTER_BYTES = 20 * 1024 * 1024


def _builtin_presets() -> list[LayoutPreset]:
    return [
        LayoutPreset(
            preset_id="standard_a4",
            name="标准 A4 作业 / 报告",
            category="homework",
            description="均衡自然的 A4 竖版手写参数，适合日常作业、实验报告与课程论文",
            tags=["A4", "6.0mm", "自然微扰"],
            config=LayoutConfig(preset_id="standard_a4"),
        ),
        LayoutPreset(
            preset_id="first_a_rest_b",
            name="首页抬头 A + 续页横格 B",
            category="letter",
            description="第一页自动应用抬头底稿 A（顶距 56mm 避让表头），第 2 页起自动切换标准 9mm 横格底稿 B",
            tags=["首页 A", "续页 B", "9mm 贴线"],
            config=LayoutConfig(
                preset_id="first_a_rest_b",
                text=TextConfig(
                    font_size_mm=5.8,
                    line_spacing=1.55,
                    ruled=RuledConfig(style="lines", pitch_mm=9.0, draw=False),
                ),
                page_rules=PageRulesConfig(
                    strategy="first_and_rest",
                    first_page=PageRuleOverride(
                        label="首页方案 A · 抬头",
                        background_id="bg_letterhead_a",
                        background_opacity=0.82,
                        margins_mm=MarginsMM(top=56.0, right=20.0, bottom=22.0, left=20.0),
                        ruled=RuledConfig(style="lines", pitch_mm=9.0, draw=False),
                    ),
                    rest_pages=PageRuleOverride(
                        label="续页方案 B · 横格",
                        background_id="bg_lined_9mm_b",
                        background_opacity=0.78,
                        margins_mm=MarginsMM(top=22.0, right=20.0, bottom=22.0, left=20.0),
                        ruled=RuledConfig(style="lines", pitch_mm=9.0, draw=False),
                    ),
                ),
            ),
        ),
        LayoutPreset(
            preset_id="lined_8mm",
            name="8mm 横格本精准贴线",
            category="notes",
            description="基线自动吸附 8mm 横格，适配常规横格笔记本与信纸底稿",
            tags=["8mm 横格", "贴线对齐", "笔记"],
            config=LayoutConfig(
                preset_id="lined_8mm",
                page=PageConfig(
                    size="A4",
                    width_mm=210.0,
                    height_mm=297.0,
                    margins_mm=MarginsMM(top=24.0, right=18.0, bottom=20.0, left=24.0),
                ),
                text=TextConfig(
                    font_size_mm=5.4,
                    line_spacing=1.48,
                    ruled=RuledConfig(style="lines", pitch_mm=8.0, draw=False),
                ),
                page_rules=PageRulesConfig(
                    strategy="uniform",
                    uniform=PageRuleOverride(
                        label="8mm 横格底稿",
                        background_id="bg_lined_8mm",
                        background_opacity=0.80,
                    ),
                ),
            ),
        ),
        LayoutPreset(
            preset_id="composition_grid",
            name="传统 9mm 作文方格纸",
            category="homework",
            description="逐字网格对齐，较低倾角与缩放抖动，再现工整方格稿纸观感",
            tags=["方格稿纸", "9mm 网格", "工整"],
            config=LayoutConfig(
                preset_id="composition_grid",
                page=PageConfig(
                    size="A4",
                    width_mm=210.0,
                    height_mm=297.0,
                    margins_mm=MarginsMM(top=24.0, right=18.0, bottom=22.0, left=18.0),
                ),
                text=TextConfig(
                    font_size_mm=5.8,
                    line_spacing=1.55,
                    ruled=RuledConfig(style="grid", pitch_mm=9.0, draw=False),
                ),
                perturb=PerturbConfig(
                    seed=42,
                    neatness=0.92,
                    scale_jitter=0.05,
                    slant_deg=1.5,
                    baseline_wave_amp_mm=0.22,
                    rotation_jitter_deg=0.8,
                ),
                page_rules=PageRulesConfig(
                    strategy="uniform",
                    uniform=PageRuleOverride(
                        label="9mm 作文稿纸",
                        background_id="bg_composition_grid",
                        background_opacity=0.82,
                    ),
                ),
            ),
        ),
        LayoutPreset(
            preset_id="b5_notes",
            name="B5 课堂手写笔记",
            category="notes",
            description="B5 便携开本、紧凑 5.2mm 字号与丰富的同字异形自然笔迹微扰",
            tags=["B5", "紧凑 5.2mm", "高拟真"],
            config=LayoutConfig(
                preset_id="b5_notes",
                page=PageConfig(
                    size="B5",
                    width_mm=176.0,
                    height_mm=250.0,
                    margins_mm=MarginsMM(top=18.0, right=15.0, bottom=18.0, left=15.0),
                ),
                text=TextConfig(font_size_mm=5.2, line_spacing=1.42, paragraph_spacing_mm=2.2),
                perturb=PerturbConfig(
                    seed=108,
                    neatness=0.48,
                    scale_jitter=0.10,
                    slant_deg=3.2,
                    baseline_wave_amp_mm=0.55,
                    spacing_jitter=0.10,
                    rotation_jitter_deg=1.6,
                    variant_no_repeat_window=4,
                ),
            ),
        ),
        LayoutPreset(
            preset_id="cornell_study",
            name="康奈尔笔记双栏排版",
            category="notes",
            description="左侧自动留白 58mm 线索区，右侧主体按 9mm 横格排版",
            tags=["康奈尔", "左留白", "学习笔记"],
            config=LayoutConfig(
                preset_id="cornell_study",
                page=PageConfig(
                    size="A4",
                    width_mm=210.0,
                    height_mm=297.0,
                    margins_mm=MarginsMM(top=32.0, right=16.0, bottom=42.0, left=58.0),
                ),
                text=TextConfig(
                    font_size_mm=5.5,
                    line_spacing=1.55,
                    first_line_indent_chars=0.0,
                    ruled=RuledConfig(style="lines", pitch_mm=9.0, draw=False),
                ),
                page_rules=PageRulesConfig(
                    strategy="uniform",
                    uniform=PageRuleOverride(
                        label="康奈尔底稿",
                        background_id="bg_cornell",
                        background_opacity=0.85,
                    ),
                ),
            ),
        ),
        # Letter paper: the margins hold a whole number of rules, which the preview draws.
        LayoutPreset(
            preset_id="letter_vertical",
            name="竖排信笺",
            category="letter",
            description="文字从上到下、列从右到左，写在 12mm 竖向界栏之间；格线只在预览中显示，可另选由写字机画出",
            tags=["竖排", "12mm 界栏", "信笺"],
            config=LayoutConfig(
                preset_id="letter_vertical",
                page=PageConfig(margins_mm=MarginsMM(top=28.0, right=21.0, bottom=25.0, left=21.0)),
                text=TextConfig(
                    writing_direction="vertical",
                    font_size_mm=7.0,
                    line_spacing=1.5,
                    char_spacing=0.08,
                    paragraph_spacing_mm=0.0,
                    ruled=RuledConfig(style="lines", pitch_mm=12.0, draw=False),
                ),
                optimize=OptimizeConfig(travel="greedy_2opt"),
            ),
        ),
        LayoutPreset(
            preset_id="letter_horizontal",
            name="横排信笺",
            category="letter",
            description="文字写在 10mm 横线之间；格线只在预览中显示，可另选由写字机画出",
            tags=["横排", "10mm 横线", "信笺"],
            config=LayoutConfig(
                preset_id="letter_horizontal",
                page=PageConfig(margins_mm=MarginsMM(top=32.0, right=22.0, bottom=25.0, left=22.0)),
                text=TextConfig(
                    font_size_mm=6.0,
                    line_spacing=1.25,
                    paragraph_spacing_mm=0.0,
                    ruled=RuledConfig(style="lines", pitch_mm=10.0, draw=False),
                ),
                optimize=OptimizeConfig(travel="greedy_2opt"),
            ),
        ),
        LayoutPreset(
            preset_id="overlay_exam",
            name="试卷 / 表格原版套打",
            category="overlay",
            description="严格按原文档坐标套写，自动开启半透明原页底图便于块级微调对位",
            tags=["原版套打", "底图对位", "防越界"],
            config=LayoutConfig(
                preset_id="overlay_exam",
                mode="overlay",
                text=TextConfig(font_size_mm=5.4, line_spacing=1.35),
                formula=FormulaConfig(scale=0.90),
                overlay=OverlayConfig(underlay_opacity=0.45),
            ),
        ),
        LayoutPreset(
            preset_id="fast_draft",
            name="极速草稿 / 写字机试写",
            category="draft",
            description="稀疏图表排线与更大字号，缩短笔尖落笔与空移时间，适合快速打样校准",
            tags=["快速打样", "大字号", "稀疏排线"],
            config=LayoutConfig(
                preset_id="fast_draft",
                text=TextConfig(font_size_mm=7.2, line_spacing=1.6),
                chart=ChartConfig(hatch_spacing_mm=3.2, hatch_style="parallel", hand_jitter_mm=0.15),
                perturb=PerturbConfig(seed=7, scale_jitter=0.04, slant_deg=1.5, baseline_wave_amp_mm=0.2),
            ),
        ),
    ]


@router.get("/layout/presets", responses={200: {"model": LayoutPresetsResponse}})
async def get_layout_presets(
    request: Request,
    include_builtin: bool = Query(default=True),
) -> dict[str, Any]:
    items = [p.model_dump() for p in _builtin_presets()] if include_builtin else []
    ctx: AppContext = request.app.state.ctx
    items.extend(p.model_dump() for p in ctx.presets.list())
    return {"presets": items}


@router.put("/layout/presets/{preset_id}", responses={200: {"model": LayoutPresetResponse}})
async def save_layout_preset(preset_id: str, body: LayoutPreset, request: Request) -> dict[str, Any]:
    ctx: AppContext = request.app.state.ctx
    preset = body.model_copy(update={"preset_id": preset_id})
    try:
        saved = ctx.presets.save(preset)
    except ValueError as exc:
        raise ApiError(422, "INVALID_PRESET", str(exc)) from exc
    return {"preset": saved.model_dump()}


@router.delete("/layout/presets/{preset_id}", responses={200: {"model": DeletedResponse}})
async def delete_layout_preset(preset_id: str, request: Request) -> dict[str, Any]:
    ctx: AppContext = request.app.state.ctx
    return {"deleted": ctx.presets.delete(preset_id)}


@router.get("/layout/defaults", responses={200: {"model": LayoutDefaultsResponse}})
async def get_layout_defaults(
    request: Request,
    doc_id: str | None = Query(default=None),
) -> dict[str, Any]:
    ctx: AppContext = request.app.state.ctx
    cfg = LayoutConfig()
    if doc_id:
        doc = await ctx.run_document(ctx.load_docir, doc_id)
        if doc is not None and doc.pages:
            p0 = doc.pages[0]
            if 20.0 <= p0.width_mm <= 1000.0 and 20.0 <= p0.height_mm <= 1000.0:
                cfg.page.width_mm = p0.width_mm
                cfg.page.height_mm = p0.height_mm
                if abs(p0.width_mm - 210.0) < 1.0 and abs(p0.height_mm - 297.0) < 1.0:
                    cfg.page.size = "A4"
                elif abs(p0.width_mm - 148.0) < 1.0 and abs(p0.height_mm - 210.0) < 1.0:
                    cfg.page.size = "A5"
                elif abs(p0.width_mm - 176.0) < 1.0 and abs(p0.height_mm - 250.0) < 1.0:
                    cfg.page.size = "B5"
                elif abs(p0.width_mm - 215.9) < 1.5 and abs(p0.height_mm - 279.4) < 1.5:
                    cfg.page.size = "Letter"
                else:
                    cfg.page.size = "custom"
    return {"config": cfg.model_dump()}


@router.post("/layouts", status_code=202, responses={202: {"model": LayoutTaskResponse}})
async def create_layout(
    body: CreateLayoutRequest,
    request: Request,
) -> JSONResponse:
    ctx: AppContext = request.app.state.ctx
    doc, reader = await _layout_sources(ctx, body)
    cache_key = ctx.layout_cache_key_for(doc.doc_id, doc.source.sha256, reader, body.config)

    def _compose(progress_cb: ComposeProgressCB) -> tuple[list[ComposedPage], None]:
        from inkcraft.layout.composer import compose_document

        pages = compose_document(
            doc,
            reader,
            body.config,
            progress_cb=progress_cb,
            writer_resolver=ctx.writers.get,
            drawing_resolver=ctx.drawings.get,
        )
        return pages, None

    return _submit_layout(ctx, doc, reader, body.config, cache_key, _compose)


@router.post("/layouts/batch", status_code=202, responses={202: {"model": LayoutTaskResponse}})
async def create_batch_layout(body: CreateBatchLayoutRequest, request: Request) -> JSONResponse:
    """Fill the writing regions in with each row of a name list, every row on sheets of its own."""
    ctx: AppContext = request.app.state.ctx
    fields = {
        region.region_id
        for region in body.config.regions
        if region.enabled and region.role == "field" and not region.drawing_id
    }
    unknown = [column for region_id, column in body.columns.items() if region_id not in fields]
    if unknown:
        raise ApiError(422, "REGION_NOT_FOUND", f"「{'、'.join(unknown)}」对应的书写区域不存在或已停用")
    if any(set(record.texts) - set(body.columns) for record in body.records):
        raise ApiError(422, "REGION_NOT_FOUND", "名单中有内容没有对应的列")
    doc, reader = await _layout_sources(ctx, body)
    template_key = ctx.layout_cache_key_for(doc.doc_id, doc.source.sha256, reader, body.config)
    cache_key = ctx.batch_cache_key(template_key, body.source_name, body.columns, body.records)

    def _compose(progress_cb: ComposeProgressCB) -> tuple[list[ComposedPage], BatchInfo]:
        from inkcraft.layout.batch import compose_batch

        return compose_batch(
            doc,
            reader,
            body.config,
            body.source_name,
            body.columns,
            body.records,
            progress_cb=progress_cb,
            writer_resolver=ctx.writers.get,
            drawing_resolver=ctx.drawings.get,
        )

    return _submit_layout(ctx, doc, reader, body.config, cache_key, _compose)


@router.post("/roster", responses={200: {"model": RosterResponse}})
async def read_name_list(
    request: Request,
    file: UploadFile = File(...),
    sheet: str | None = Form(default=None),
) -> dict[str, Any]:
    """Read a name list (.xlsx or .csv) as text. Nothing is stored."""
    from inkcraft.docparse.roster import RosterError, read_roster

    ctx: AppContext = request.app.state.ctx
    filename = Path(file.filename or "").name
    data = await file.read(MAX_ROSTER_BYTES + 1)
    if len(data) > MAX_ROSTER_BYTES:
        raise ApiError(413, "FILE_TOO_LARGE", "名单文件超过 20MB 限制")
    try:
        roster = await ctx.run_slow(read_roster, data, filename, sheet)
    except RosterError as exc:
        raise ApiError(422, "INVALID_ROSTER", str(exc)) from exc
    return {
        "filename": filename,
        "sheet": roster.sheet,
        "sheets": roster.sheets,
        "columns": roster.columns,
        "rows": [{"row": row, "cells": cells} for row, cells in roster.rows],
        "notices": roster.notices,
    }


async def _layout_sources(
    ctx: AppContext, body: CreateLayoutRequest | CreateBatchLayoutRequest
) -> tuple[DocIR, HwFontReader | None]:
    """The document and writer to compose with."""
    # Left out without a word, a missing signature would only be noticed on paper
    for region in body.config.regions:
        if region.writes_something and region.drawing_id and ctx.drawings.get(region.drawing_id) is None:
            raise ApiError(
                422, "DRAWING_NOT_FOUND", f"「{region.name}」用的签名或图形已不在素材库，请移除这个区域后重新放置"
            )
    if not body.doc_id or body.doc_id == REGIONS_ONLY_DOC_ID:
        from inkcraft.docparse.docir import DocPageInfo, DocSource

        doc = DocIR(
            doc_id=REGIONS_ONLY_DOC_ID,
            source=DocSource(
                type="text",
                filename=REGIONS_ONLY_NAME,
                sha256=REGIONS_ONLY_SHA,
                parser="regions-only",
            ),
            pages=[
                DocPageInfo(
                    page_index=0,
                    width_mm=body.config.page.width_mm,
                    height_mm=body.config.page.height_mm,
                    image=None,
                )
            ],
            blocks=[],
        )
    else:
        doc = await ctx.run_document(ctx.load_docir, body.doc_id)
        if doc is None:
            raise ApiError(404, "DOCUMENT_NOT_FOUND", f"文档不存在或尚未解析完成: {body.doc_id}")

    writer_id = body.writer_id or ctx.writers.active_writer_id
    reader = ctx.writers.get(writer_id) if writer_id else None
    if body.writer_id and reader is None:
        raise ApiError(404, "WRITER_NOT_FOUND", f"未找到书写者: {body.writer_id}")
    return doc, reader


def _submit_layout(
    ctx: AppContext,
    doc: DocIR,
    reader: HwFontReader | None,
    config: LayoutConfig,
    cache_key: str,
    compose: Callable[[ComposeProgressCB], tuple[list[ComposedPage], BatchInfo | None]],
) -> JSONResponse:
    """Compose in the background, or point at the stored result of the same input."""
    resolved_writer_id = reader.meta.writer_id if reader is not None else "builtin"
    cached = ctx.db.find_layout_by_cache_key(cache_key)
    if cached is not None:
        cached_id = cached["layout_id"]
        if ctx.db.use_layout(cached_id) and (ctx.layout_dir(cached_id) / "meta.json").is_file():
            def _cached_hit(_task_id: str, report) -> dict[str, Any]:
                report("cache_hit", 95.0, "命中排版缓存", None, None)
                return {
                    "layout_id": cached_id,
                    "doc_id": doc.doc_id,
                    "writer_id": resolved_writer_id,
                    "page_count": cached["page_count"],
                    "cached": True,
                }

            task_id = ctx.tasks.submit(
                "compose",
                _cached_hit,
                initial_stage="cache_hit",
                initial_message="命中排版缓存",
            )
            return JSONResponse(
                status_code=202,
                content={"layout_id": cached_id, "task_id": task_id},
            )

    layout_id = f"ly_{uuid.uuid4().hex[:10]}"

    def _run_compose(_task_id: str, report) -> dict[str, Any]:
        def _cb(stage: str, pct: float, msg: str) -> None:
            norm_pct = pct * 100.0 if 0.0 <= pct <= 1.0 else pct
            report(stage, min(88.0, norm_pct), msg, None, None)

        pages, batch = compose(_cb)
        report("optimize", 88.0, "正在优化书写路径", None, None)

        def _on_page(done: int, total: int) -> None:
            report("optimize", 88.0 + 11.0 * done / total, f"正在优化书写路径，第 {done}/{total} 页", None, None)

        meta = ctx.save_layout_pages(
            layout_id=layout_id,
            doc_id=doc.doc_id,
            writer_id=resolved_writer_id,
            cache_key=cache_key,
            config=config,
            pages=pages,
            batch=batch,
            on_page=_on_page,
        )
        return {
            "layout_id": layout_id,
            "doc_id": doc.doc_id,
            "writer_id": resolved_writer_id,
            "page_count": meta["page_count"],
            "cached": False,
        }

    task_id = ctx.tasks.submit(
        "compose",
        _run_compose,
        initial_stage="queued",
        initial_message="正在生成单线手写排版路径",
    )
    return JSONResponse(
        status_code=202,
        content={"layout_id": layout_id, "task_id": task_id},
    )


@router.get("/layouts/{layout_id}", responses={200: {"model": LayoutDetail}})
async def get_layout(layout_id: str, request: Request) -> dict[str, Any]:
    ctx: AppContext = request.app.state.ctx
    ctx.use_layout(layout_id)
    row = ctx.db.get_layout(layout_id)
    if row is None:
        raise ApiError(404, "LAYOUT_NOT_FOUND", f"排版结果不存在或仍在生成中: {layout_id}")
    return {
        "layout_id": row["layout_id"],
        "writer_id": row["writer_id"],
        "doc_id": row["doc_id"],
        "page_count": row["page_count"],
        "config": row["config"],
        "pages": row["pages"],
        "batch": row["batch"],
    }


@router.get(
    "/layouts/{layout_id}/pages/{page_index}/paths",
    responses={200: {"model": PagePathsJson, "content": {"application/octet-stream": {}}}},
)
async def get_layout_page_paths(
    layout_id: str,
    request: Request,
    page_index: int = PathParam(..., ge=0),
    format: Literal["json", "f32"] = Query(default="json"),
) -> Response:
    ctx: AppContext = request.app.state.ctx
    pdir = ctx.layout_dir(layout_id) / "pages"
    ctx.use_layout(layout_id)

    if format == "f32":
        f32_path = pdir / f"{page_index}.f32"
        hdr_path = pdir / f"{page_index}.f32.headers.json"
        if f32_path.is_file() and hdr_path.is_file():
            data = f32_path.read_bytes()
            headers = json.loads(hdr_path.read_text(encoding="utf-8"))
            return Response(
                content=data,
                media_type="application/octet-stream",
                headers={str(k): str(v) for k, v in headers.items()},
            )

        page = ctx.load_composed_page(layout_id, page_index)
        if page is None:
            raise ApiError(
                404,
                "PAGE_NOT_FOUND",
                f"排版 '{layout_id}' 第 {page_index + 1} 页不存在",
            )
        from inkcraft.layout.export import export_page_f32

        data, headers = export_page_f32(page)
        return Response(
            content=data,
            media_type="application/octet-stream",
            headers={str(k): str(v) for k, v in headers.items()},
        )

    json_path = pdir / f"{page_index}.json"
    if json_path.is_file():
        return Response(content=json_path.read_bytes(), media_type="application/json")

    page = ctx.load_composed_page(layout_id, page_index)
    if page is None:
        raise ApiError(
            404,
            "PAGE_NOT_FOUND",
            f"排版 '{layout_id}' 第 {page_index + 1} 页不存在",
        )
    from inkcraft.layout.export import export_page_json

    return JSONResponse(content=export_page_json(layout_id, page))


@router.get("/layouts/{layout_id}/pages/{page_index}/gcode")
async def get_layout_page_gcode(
    layout_id: str,
    request: Request,
    page_index: int = PathParam(..., ge=0),
    profile_id: str | None = Query(default=None),
) -> PlainTextResponse:
    ctx: AppContext = request.app.state.ctx
    profile = ctx.db.get_profile(profile_id) if profile_id else ctx.get_active_profile()
    if profile is None:
        raise ApiError(404, "PROFILE_NOT_FOUND", f"未找到机台档案: {profile_id}")

    layout = ctx.db.get_layout(layout_id)
    # Whoever sends the file sets the zero with the pen it starts with.
    _, shifts = await asyncio.to_thread(ctx.nib_compensation, layout, page_index, 0, profile)
    compiled = await asyncio.to_thread(
        ctx.compile_layout_page,
        layout_id,
        page_index,
        profile,
        validate_bounds=False,
        pen_shifts=shifts,
    )
    pens = layout_pens(layout["config"]) if layout else []
    return PlainTextResponse(
        content=compiled.to_download_text([p["color"] for p in pens]),
        headers={
            "Content-Disposition": f'attachment; filename="{layout_id}_p{page_index}.gcode"'
        },
    )


def _page_underlay(
    ctx: AppContext, config: LayoutConfig, doc: DocIR | None, page: ComposedPage, doc_page: int
) -> Underlay | None:
    """The underlay the canvas shows for this page (see ``VectorCanvasStage.tsx``).

    ``doc_page`` is the page of the document it was made from.
    """
    if config.mode == "overlay" and doc is not None:
        info = doc.pages[doc_page] if doc_page < len(doc.pages) else None
        if doc.source.type == "pdf" or (info is not None and info.image):
            return Underlay(
                path=ctx.doc_dir(doc.doc_id) / "pages" / f"{doc_page}.png",
                rect_mm=(0.0, 0.0, page.width_mm, page.height_mm),
                opacity=config.overlay.underlay_opacity,
            )
    if not page.background_id:
        return None
    try:
        path, size_mm = load_background(ctx, page.background_id)
    except ApiError:  # malformed id: the canvas shows no underlay either
        return None
    return Underlay(
        path=path,
        rect_mm=background_rect_mm(config.page, page.width_mm, page.height_mm, size_mm),
        opacity=min(1.0, max(0.0, page.background_opacity)),
    )


def _render_export(
    ctx: AppContext,
    row: dict[str, Any],
    doc: DocIR | None,
    fmt: Literal["pdf", "svg"],
    page_index: int | None,
    ink: str,
    underlay: bool,
) -> tuple[bytes, str]:
    """Blocking part of the export: returns the file and its name."""
    layout_id = row["layout_id"]
    config = LayoutConfig.model_validate(row["config"])
    name = doc.source.filename if doc is not None else ""
    # Titles may contain dots of their own, so only file types are cut off
    if Path(name).suffix.lower() in {".docx", ".pdf", ".txt", ".md"}:
        name = Path(name).stem
    name = name or layout_id

    template_pages = (row["batch"] or {}).get("template_pages", [])
    pen_colors = [p["color"] for p in layout_pens(row["config"])]

    def load(index: int) -> tuple[ComposedPage, Underlay | None]:
        page = ctx.load_composed_page(layout_id, index)
        if page is None:
            raise ApiError(404, "PAGE_NOT_FOUND", f"排版 '{layout_id}' 第 {index + 1} 页不存在")
        # Each row of a name list fills in the same pages of the document again
        doc_page = template_pages[index] if index < len(template_pages) else index
        return page, _page_underlay(ctx, config, doc, page, doc_page) if underlay else None

    if fmt == "svg":
        index = page_index or 0
        page, sheet = load(index)
        data = export_svg(page, sheet, ink=ink, title=name, pen_colors=pen_colors)
        return data, f"{name}_第{index + 1}页.svg"
    indexes = range(row["page_count"]) if page_index is None else [page_index]
    data = export_pdf((load(i) for i in indexes), ink=ink, title=name, pen_colors=pen_colors)
    return data, f"{name}.pdf" if page_index is None else f"{name}_第{page_index + 1}页.pdf"


@router.get(
    "/layouts/{layout_id}/export",
    response_class=Response,
    responses={
        200: {
            "description": "PDF or SVG file",
            "content": {
                "application/pdf": {"schema": {"type": "string", "format": "binary"}},
                "image/svg+xml": {"schema": {"type": "string", "format": "binary"}},
            },
        }
    },
)
async def export_layout(
    layout_id: str,
    request: Request,
    format: Literal["pdf", "svg"] = Query(),
    page_index: int | None = Query(
        default=None, ge=0, description="Omitted: every page (PDF) or the first page (SVG)"
    ),
    ink: str = Query(
        default="#1B365D",
        pattern=r"^#[0-9A-Fa-f]{6}$",
        description="Multi-colour layouts use the colours of their pens instead",
    ),
    underlay: bool = Query(default=False),
) -> Response:
    """Download the composed handwriting as a vector file at its physical size."""
    ctx: AppContext = request.app.state.ctx
    ctx.use_layout(layout_id)
    row = ctx.db.get_layout(layout_id)
    if row is None:
        raise ApiError(404, "LAYOUT_NOT_FOUND", f"排版结果不存在或仍在生成中: {layout_id}")
    doc = await ctx.run_document(ctx.load_docir, row["doc_id"])
    data, filename = await ctx.run_slow(
        _render_export, ctx, row, doc, format, page_index, ink, underlay
    )
    return Response(
        content=data,
        media_type="application/pdf" if format == "pdf" else "image/svg+xml",
        headers={"Content-Disposition": attachment_header(filename, f"{layout_id}.{format}")},
    )


@router.post("/math/preview", responses={200: {"model": MathPreviewResponse}})
async def preview_math_latex(
    body: MathPreviewRequest,
    request: Request,
) -> dict[str, Any]:
    """Render live handwritten stroke preview for any LaTeX formula string."""
    ctx: AppContext = request.app.state.ctx
    from inkcraft.layout.math_typesetter import translate_math_strokes, typeset_math
    from inkcraft.layout.perturb import scope_rng
    from inkcraft.writers.selector import VariantSelector

    font_pkg = None
    wid = body.writer_id or ctx.writers.active_writer_id
    if wid:
        try:
            font_pkg = ctx.writers.get(wid)
        except Exception:
            font_pkg = None
    if font_pkg is None:
        font_pkg = ctx.writers.get()

    try:
        selector = VariantSelector(font_pkg, fallback_policy="builtin_single_line")
        upm = float(font_pkg.meta.units_per_em) if font_pkg is not None else 1000.0
        base_u = float(font_pkg.meta.baseline_y) if font_pkg is not None else 800.0
        cfg = PerturbConfig(neatness=0.92, spacing_jitter=0.02, baseline_wave_amp_mm=0.05)
        ml = typeset_math(
            body.latex,
            selector,
            font_size_mm=float(body.font_size_mm),
            formula_scale=float(body.formula_scale),
            inner_row_spacing=float(body.inner_row_spacing),
            display=bool(body.display),
            perturb_cfg=cfg,
            rng=scope_rng(42, "math_preview"),
            units_per_em=upm,
            baseline_u=base_u,
        )
        pad = 2.0
        pts_list = translate_math_strokes(ml, pad, pad + ml.height_mm, scale=1.0)
        return {
            "ok": True,
            "latex": body.latex,
            "width_mm": round(max(12.0, ml.width_mm + pad * 2.0), 2),
            "height_mm": round(max(8.0, ml.total_height_mm + pad * 2.0), 2),
            "strokes": [[round(float(v), 2) for v in st.reshape(-1)] for st in pts_list if len(st) >= 2],
            "error": None,
        }
    except Exception as exc:
        return {
            "ok": False,
            "latex": body.latex,
            "width_mm": 60.0,
            "height_mm": 18.0,
            "strokes": [],
            "error": str(exc),
        }
