"""Smart Reflow composition mode with adaptive multi-frame/page breaking."""

from __future__ import annotations

from inkcraft.api.schemas import (
    ComposedPage,
    LayoutConfig,
    MarginsMM,
    MissingGlyphBox,
    PageRuleOverride,
    PlacedBlockBox,
    RuledConfig,
    WritingRegion,
)
from inkcraft.docparse.docir import ChartData, DocIR
from inkcraft.docparse.inline_math import is_symbol_def_block
from inkcraft.layout.chart_renderer import render_chart
from inkcraft.layout.compose.finalize import finalize_page
from inkcraft.layout.compose.reflow_helpers import (
    ReflowPageBuf,
    collect_remaining_atoms,
    compute_inline_figure_size,
    compute_line_need_height,
    compute_ruled_line_slot,
    estimate_text_lines_end_y,
    is_figure_caption_for_neighbor,
    is_table_caption_for_next,
    resolve_table_geometry,
    resolve_wrap_band_for_obstacles,
    ruled_formula_slot,
    skip_float_vertical_for_obstacles,
)
from inkcraft.layout.compose.regions import RegionFit, compose_field_region
from inkcraft.layout.compose.rules import (
    SKIP_IN_REFLOW,
    ComposeProgressCB,
    DrawingResolver,
    SelectorGetter,
    append_math_missing_boxes,
    build_block_box_label,
    compute_effective_line_pitch_mm,
    count_missing_chars,
    diff_counts,
    estimate_cjk_advance_ratio,
    matches_page_scope,
    max_explicit_region_page,
    merge_counts,
    resolve_page_rule,
    resolve_page_size,
    resolve_writing_area_typography,
)
from inkcraft.layout.math_typesetter import MathLayout, translate_math_strokes, typeset_math
from inkcraft.layout.perturb import scope_rng
from inkcraft.layout.pinyin import PinyinSetter, pinyin_line_ratio
from inkcraft.layout.shaper import (
    EmittedStroke,
    ShapedLine,
    break_atoms_into_lines,
    emit_shaped_line,
    generate_ruled_strokes,
    shape_inlines,
)
from inkcraft.layout.table_renderer import measure_table_height, render_table

# Backward-compatible aliases for internal callers
_is_table_caption_for_next = is_table_caption_for_next
_is_figure_caption_for_neighbor = is_figure_caption_for_neighbor
_compute_inline_figure_size = compute_inline_figure_size
_ReflowPageBuf = ReflowPageBuf
_collect_remaining_atoms = collect_remaining_atoms
_resolve_table_geometry = resolve_table_geometry


def compose_reflow(
    doc: DocIR,
    get_selector: SelectorGetter,
    config: LayoutConfig,
    progress_cb: ComposeProgressCB | None,
    fits_out: list[RegionFit] | None = None,
    drawing_resolver: DrawingResolver | None = None,
) -> list[ComposedPage]:
    """Compose a document in adaptive Smart Reflow mode across frames and pages."""
    page_w, page_h = resolve_page_size(config)
    para_gap = float(config.text.paragraph_spacing_mm)

    pages: list[_ReflowPageBuf] = [_ReflowPageBuf(page_index=0)]
    cur_page = pages[0]

    margins: MarginsMM = config.page.margins_mm
    active_rule: PageRuleOverride = resolve_page_rule(0, config)
    body_frames: list[WritingRegion | None] = [None]
    frame_idx: int = 0
    x0: float = margins.left
    content_w: float = max(25.0, page_w - margins.left - margins.right)
    y_top: float = margins.top
    y_bottom: float = max(y_top + 25.0, page_h - margins.bottom)
    base_font: float = float(config.text.font_size_mm)
    line_spacing: float = float(config.text.line_spacing)
    line_spacing_mm: float | None = (
        float(config.text.line_spacing_mm) if config.text.line_spacing_mm is not None else None
    )
    char_spacing: float = float(config.text.char_spacing)
    char_sx: float = float(config.text.char_scale_x)
    char_sy: float = float(config.text.char_scale_y)
    ruled: RuledConfig = config.text.ruled
    ruled_active: bool = ruled.style in {"lines", "grid"}
    ruled_pitch: float = float(ruled.pitch_mm)
    grid_pitch: float | None = ruled_pitch if ruled.style == "grid" else None
    ruled_p = ruled_pitch if ruled_active else 0.0
    base_pitch: float = compute_effective_line_pitch_mm(
        base_font, line_spacing, line_spacing_mm, char_sy, ruled_pitch_mm=ruled_p
    )
    auto_font_ratio = float(config.text.auto_font_ratio)
    if config.pinyin.mode == "all":  # leave room for the pinyin within the wanted number of lines
        auto_font_ratio = min(auto_font_ratio, 0.98 / pinyin_line_ratio(config.pinyin))
    selector, units_per_em, baseline_u, active_wid = get_selector(None)
    cursor_y = y_top
    line_counter = 0

    def _compute_pitch(font_mm: float) -> float:
        rp = ruled_pitch if ruled_active else 0.0
        return compute_effective_line_pitch_mm(
            font_mm, line_spacing, line_spacing_mm, char_sy, ruled_pitch_mm=rp
        )

    def _record_fb(before_snap: dict[str, int], target_sel=None, target_page: _ReflowPageBuf | None = None) -> None:
        sel = target_sel if target_sel is not None else selector
        p = target_page if target_page is not None else cur_page
        merge_counts(p.fallback_counts, diff_counts(before_snap, sel.fallback_counts))

    def _apply_frame(pbuf: _ReflowPageBuf, idx: int) -> None:
        nonlocal frame_idx, x0, content_w, y_top, y_bottom, para_gap
        nonlocal base_font, line_spacing, line_spacing_mm, char_spacing, ruled, ruled_active, ruled_pitch, grid_pitch, base_pitch
        nonlocal selector, units_per_em, baseline_u, active_wid, cursor_y

        frame_idx = idx
        fr = body_frames[idx] if idx < len(body_frames) else None
        page_lpp = active_rule.lines_per_page if active_rule.lines_per_page is not None else config.text.lines_per_page
        page_cpl = active_rule.chars_per_line if active_rule.chars_per_line is not None else config.text.chars_per_line
        page_auto_font = (
            bool(active_rule.auto_font_size)
            if active_rule.auto_font_size is not None
            else bool(config.text.auto_font_size)
        )
        if fr is None:
            x0 = float(margins.left)
            content_w = max(25.0, page_w - float(margins.left) - float(margins.right))
            y_top = float(margins.top)
            y_bottom = max(y_top + 25.0, page_h - float(margins.bottom))
            raw_font = (
                float(active_rule.font_size_mm)
                if active_rule.font_size_mm is not None
                else float(config.text.font_size_mm)
            )
            line_spacing = (
                float(active_rule.line_spacing)
                if active_rule.line_spacing is not None
                else float(config.text.line_spacing)
            )
            raw_lspace_mm = (
                float(active_rule.line_spacing_mm)
                if active_rule.line_spacing_mm is not None
                else (float(config.text.line_spacing_mm) if config.text.line_spacing_mm is not None else None)
            )
            para_gap = (
                float(active_rule.paragraph_spacing_mm)
                if active_rule.paragraph_spacing_mm is not None
                else float(config.text.paragraph_spacing_mm)
            )
            raw_cspace = float(config.text.char_spacing)
            selector, units_per_em, baseline_u, active_wid = get_selector(active_rule.writer_id)
            eff_lpp = page_lpp
            eff_cpl = page_cpl
            eff_auto_font = page_auto_font
            lpp_ref_h = y_bottom - y_top
        else:
            x0 = float(fr.x_mm)
            content_w = max(12.0, float(fr.width_mm))
            y_top = float(fr.y_mm)
            y_bottom = max(y_top + 8.0, float(fr.y_mm) + float(fr.height_mm))
            raw_font = float(
                fr.font_size_mm
                or active_rule.font_size_mm
                or config.text.font_size_mm
            )
            line_spacing = float(
                fr.line_spacing
                if fr.line_spacing is not None
                else (active_rule.line_spacing if active_rule.line_spacing is not None else config.text.line_spacing)
            )
            if fr.line_spacing_mm is not None:
                raw_lspace_mm = float(fr.line_spacing_mm)
            elif active_rule.line_spacing_mm is not None:
                raw_lspace_mm = float(active_rule.line_spacing_mm)
            elif config.text.line_spacing_mm is not None:
                raw_lspace_mm = float(config.text.line_spacing_mm)
            else:
                raw_lspace_mm = None
            para_gap = float(
                fr.paragraph_spacing_mm
                if fr.paragraph_spacing_mm is not None
                else (
                    active_rule.paragraph_spacing_mm
                    if active_rule.paragraph_spacing_mm is not None
                    else config.text.paragraph_spacing_mm
                )
            )
            raw_cspace = float(
                fr.char_spacing
                if fr.char_spacing is not None
                else config.text.char_spacing
            )
            selector, units_per_em, baseline_u, active_wid = get_selector(
                fr.writer_id or active_rule.writer_id
            )
            if fr.lines_per_page is not None:
                eff_lpp = fr.lines_per_page
                lpp_ref_h = y_bottom - y_top
            else:
                eff_lpp = page_lpp
                lpp_ref_h = sum(max(8.0, float(b.height_mm)) for b in body_frames if b is not None) or (y_bottom - y_top)
            eff_cpl = fr.chars_per_line if fr.chars_per_line is not None else page_cpl
            eff_auto_font = bool(fr.auto_font_size) if fr.auto_font_size is not None else page_auto_font

        cjk_adv = estimate_cjk_advance_ratio(selector, units_per_em)
        resolved = resolve_writing_area_typography(
            area_w_mm=content_w,
            area_h_mm=max(8.0, y_bottom - y_top),
            font_size_mm=raw_font,
            line_spacing=line_spacing,
            line_spacing_mm=raw_lspace_mm,
            char_spacing=raw_cspace,
            char_scale_x=char_sx,
            char_scale_y=char_sy,
            ruled_style=ruled.style,
            ruled_pitch_mm=float(ruled.pitch_mm),
            lines_per_page=eff_lpp,
            chars_per_line=eff_cpl,
            auto_font_size=eff_auto_font,
            auto_font_ratio=auto_font_ratio,
            cjk_advance_ratio=cjk_adv,
            lpp_reference_h_mm=lpp_ref_h,
        )
        base_font = resolved.font_size_mm
        line_spacing_mm = resolved.line_spacing_mm
        char_spacing = resolved.char_spacing
        ruled_pitch = resolved.ruled_pitch_mm
        grid_pitch = resolved.grid_col_pitch_mm
        base_pitch = _compute_pitch(base_font)
        pbuf.writer_id = active_wid
        cursor_y = y_top

    def _activate_page_rule(pbuf: _ReflowPageBuf) -> None:
        nonlocal margins, active_rule, body_frames, ruled, ruled_active, ruled_pitch, grid_pitch

        rule = resolve_page_rule(pbuf.page_index, config)
        active_rule = rule
        margins = rule.margins_mm if rule.margins_mm is not None else config.page.margins_mm
        ruled = rule.ruled if rule.ruled is not None else config.text.ruled
        ruled_active = ruled.style in {"lines", "grid"}
        ruled_pitch = float(ruled.pitch_mm)
        grid_pitch = ruled_pitch if ruled.style == "grid" else None

        matching_body = sorted(
            [
                r
                for r in config.regions
                if r.enabled and r.role == "body" and matches_page_scope(r.page_scope, pbuf.page_index)
            ],
            key=lambda r: (r.order, r.y_mm, r.x_mm),
        )
        body_frames = list(matching_body) if matching_body else [None]

        pbuf.applied_rule_label = rule.label
        pbuf.background_id = rule.background_id
        pbuf.background_opacity = float(rule.background_opacity)

        _apply_frame(pbuf, 0)

        if ruled.draw and ruled.style != "none":
            r_rng = scope_rng(config.perturb.seed, "ruled", pbuf.page_index)
            pbuf.strokes.extend(
                generate_ruled_strokes(
                    page_w,
                    page_h,
                    margins,
                    ruled,
                    rng=r_rng,
                    pitch_override_mm=ruled_pitch,
                    col_pitch_mm=grid_pitch,
                )
            )

    _activate_page_rule(cur_page)

    def _new_page() -> None:
        nonlocal cur_page
        if frame_idx + 1 < len(body_frames):
            _apply_frame(cur_page, frame_idx + 1)
            return
        cur_page = _ReflowPageBuf(page_index=len(pages))
        pages.append(cur_page)
        _activate_page_rule(cur_page)

    def _block_font_and_layout(blk) -> tuple[float, str, float, float, float, float]:
        blk_font = base_font
        blk_align = config.text.align
        indent_mm = 0.0
        left_offset = 0.0
        before_gap = 0.0
        after_gap = para_gap

        if blk.type == "heading":
            scale_map = {1: 1.32, 2: 1.16, 3: 1.08}
            blk_font = min(24.0, base_font * scale_map.get(blk.level, 1.04))
            blk_align = "center" if blk.level == 1 else "left"
            before_gap = para_gap * 0.8 if cursor_y > y_top + 1.0 else 0.0
            after_gap = para_gap * 0.9
        elif blk.type == "paragraph":
            pitch = grid_pitch if grid_pitch is not None else base_font
            if is_symbol_def_block(blk):
                indent_chars = max(2.0, float(config.text.first_line_indent_chars))
                left_offset = min(indent_chars * pitch, max(0.0, content_w - 20.0))
                indent_mm = 0.0
                blk_align = "left"
                after_gap = para_gap * 0.65
            else:
                indent_mm = float(config.text.first_line_indent_chars) * pitch
        elif blk.type == "list_item":
            left_offset = base_font * 1.1
            blk_align = "left"
            after_gap = para_gap * 0.5
        elif blk.type == "caption":
            blk_font = max(3.5, base_font * 0.85)
            blk_align = "center"
            after_gap = para_gap * 0.7

        return blk_font, blk_align, indent_mm, left_offset, before_gap, after_gap

    ordered_blocks = sorted(doc.blocks, key=lambda b: b.reading_order)
    active_blocks = [b for b in ordered_blocks if b.type not in SKIP_IN_REFLOW]

    float_images_by_page: dict[int, list] = {}
    flow_blocks = []
    for blk in active_blocks:
        if (
            blk.type in {"chart", "figure"}
            and getattr(blk, "placement", "inline") == "float"
            and getattr(blk, "float_box_mm", None)
            and len(blk.float_box_mm) == 4
            and (blk.chart is not None or blk.image_path)
        ):
            pidx = max(0, int(blk.page_index or 0))
            float_images_by_page.setdefault(pidx, []).append(blk)
        else:
            flow_blocks.append(blk)

    def _pinyin_setter(target_blk, sel, font_mm: float) -> PinyinSetter | None:
        if config.pinyin.mode == "off":
            return None
        return PinyinSetter(
            target_blk.inlines,
            config.pinyin,
            sel,
            font_mm=font_mm,
            scale_y=char_sy,
            units_per_em=units_per_em,
            baseline_u=baseline_u,
        )

    def _resolve_wrap_band(pidx: int, line_x0: float, band_w: float, y0: float, y1: float) -> tuple[float, float, float | None]:
        return resolve_wrap_band_for_obstacles(
            float_images_by_page.get(pidx, []), line_x0, band_w, y0, y1
        )

    def _skip_float_vertical(pidx: int, y0: float, req_h: float) -> float:
        return skip_float_vertical_for_obstacles(float_images_by_page.get(pidx, []), y0, req_h)

    def _estimate_text_lines_end_y(
        lines_list: list[ShapedLine],
        blk_font: float,
        blk_pitch: float,
        start_y: float,
        after_gap: float,
        *,
        include_after_gap: bool,
    ) -> float:
        return estimate_text_lines_end_y(
            lines_list,
            blk_font,
            blk_pitch,
            start_y,
            y_top,
            after_gap,
            f_gap=float(config.formula.line_spacing_mm),
            ruled_active=ruled_active,
            ruled_pitch=ruled_pitch,
            include_after_gap=include_after_gap,
        )

    def _estimate_next_text_block_end_y(
        target_blk,
        start_y: float,
        *,
        include_after_gap: bool,
    ) -> float:
        """Measure end Y of an upcoming text block using a dry-run selector."""
        t_font, _, t_indent, t_left_off, t_before_gap, t_after_gap = _block_font_and_layout(target_blk)
        t_avail_w = max(20.0, content_w - t_left_off)
        dry_sel = selector.clone()
        t_rng = scope_rng(config.perturb.seed, "shape", target_blk.block_id)
        t_atoms = shape_inlines(
            target_blk.inlines,
            dry_sel,
            font_size_mm=t_font,
            char_spacing=char_spacing,
            formula_scale=config.formula.scale,
            max_width_mm=t_avail_w,
            perturb_cfg=config.perturb,
            rng=t_rng,
            units_per_em=units_per_em,
            baseline_u=baseline_u,
            grid_pitch_mm=grid_pitch if target_blk.type == "paragraph" else None,
            inner_row_spacing=config.formula.inner_row_spacing,
            char_scale_x=char_sx,
            pinyin=_pinyin_setter(target_blk, dry_sel, t_font),
        )
        t_lines = break_atoms_into_lines(
            t_atoms,
            line_width_mm=t_avail_w,
            first_line_indent_mm=t_indent,
            font_size_mm=t_font,
        )
        if not t_lines:
            return start_y
        return _estimate_text_lines_end_y(
            t_lines,
            t_font,
            _compute_pitch(t_font),
            max(y_top, start_y + t_before_gap),
            t_after_gap,
            include_after_gap=include_after_gap,
        )

    def _measure_formula(target_blk, next_blk) -> tuple[MathLayout, float, float, float, float]:
        """Typeset a display formula: `(layout, scale, height_mm, needed_height_mm, top_offset_mm)`."""
        ml = typeset_math(
            target_blk.latex,
            selector,
            font_size_mm=base_font * 1.05,
            formula_scale=config.formula.scale,
            inner_row_spacing=config.formula.inner_row_spacing,
            display=True,
            perturb_cfg=config.perturb,
            rng=scope_rng(config.perturb.seed, "formula_block", target_blk.block_id),
            units_per_em=units_per_em,
            baseline_u=baseline_u,
        )
        scale = 1.0
        if ml.width_mm > content_w * 0.96 and ml.width_mm > 1e-3:
            scale = max(0.55, (content_w * 0.96) / ml.width_mm)
        height = ml.total_height_mm * scale
        f_gap = float(config.formula.line_spacing_mm)
        if ruled_active and ruled_pitch > 0:
            band, offset = ruled_formula_slot(
                height, ruled_pitch, f_gap, 0.1 * base_font, _free_above_text(next_blk)
            )
            return ml, scale, height, band, offset
        return ml, scale, height, max(base_font * 0.72, height + f_gap), 0.5 * f_gap

    def _free_above_text(next_blk) -> float:
        """Empty space between the rule and the characters of the next block's first line, if it is plain text."""
        if next_blk is None or not next_blk.inlines or config.pinyin.mode != "off":
            return 0.0
        if any(inline.t != "text" for inline in next_blk.inlines):
            return 0.0
        font = _block_font_and_layout(next_blk)[0]
        _, step_h = compute_ruled_line_slot(
            y_top, y_top, _compute_pitch(font), ruled_pitch, has_inline_math=False, f_gap=0.0
        )
        return max(0.0, step_h - 0.15 * ruled_pitch - 0.82 * font * char_sy)

    def _formula_top(start_y: float, req_h: float) -> float:
        """First free position for a display formula; on ruled paper it starts at a rule."""
        y = _skip_float_vertical(cur_page.page_index, start_y, req_h)
        if not (ruled_active and ruled_pitch > 0):
            return y
        for _ in range(12):
            y, _step = compute_ruled_line_slot(y, y_top, req_h, ruled_pitch, has_inline_math=False, f_gap=0.0)
            free_y = _skip_float_vertical(cur_page.page_index, y, req_h)
            if free_y <= y + 1e-6:
                break
            y = free_y
        return y

    total_blocks = max(1, len(flow_blocks))

    for b_idx, blk in enumerate(flow_blocks):
        if progress_cb is not None and (b_idx % 4 == 0 or b_idx == total_blocks - 1):
            progress_cb(
                "compose",
                0.05 + 0.85 * ((b_idx + 1) / total_blocks),
                f"正在重排块 {b_idx + 1}/{total_blocks} ({blk.type})",
            )

        # 1. Display Formula Block
        if blk.type == "formula_block" and blk.latex:
            sel_before = selector
            fb_before = dict(sel_before.fallback_counts)
            f_next = flow_blocks[b_idx + 1] if b_idx + 1 < len(flow_blocks) else None
            ml, f_scale, f_h, req_h, f_offset = _measure_formula(blk, f_next)
            cursor_y = _formula_top(cursor_y, req_h)
            if cursor_y + req_h > y_bottom + 0.05 and cursor_y > y_top + 1.0:
                _record_fb(fb_before, sel_before, cur_page)
                _new_page()
                # Re-typeset on new page in case writer/font/width changed
                sel_before = selector
                fb_before = dict(sel_before.fallback_counts)
                ml, f_scale, f_h, req_h, f_offset = _measure_formula(blk, f_next)
                cursor_y = _formula_top(cursor_y, req_h)

            f_y0 = cursor_y + f_offset
            if f_offset > 0.0 and f_y0 + f_h > y_bottom:
                f_y0 = max(cursor_y, y_bottom - f_h)
            fx = x0 + max(0.0, 0.5 * (content_w - ml.width_mm * f_scale))
            f_base_y = f_y0 + ml.height_mm * f_scale
            for st in translate_math_strokes(ml, fx, f_base_y, scale=f_scale):
                cur_page.strokes.append(
                    EmittedStroke(pts=st, kind="formula", block_id=blk.block_id, reversible=False)
                )
            append_math_missing_boxes(
                cur_page.missing_glyphs,
                ml,
                x_mm=fx,
                baseline_y_mm=f_base_y,
                scale=f_scale,
                page_index=cur_page.page_index,
                block_id=blk.block_id,
                latex=blk.latex,
                policy=selector.fallback_policy,
            )
            cur_page.placed_blocks.append(
                PlacedBlockBox(
                    block_id=blk.block_id,
                    block_type="formula_block",
                    page_index=cur_page.page_index,
                    bbox_mm=[
                        round(fx, 2),
                        round(f_y0, 2),
                        round(fx + ml.width_mm * f_scale, 2),
                        round(f_y0 + f_h, 2),
                    ],
                    label=build_block_box_label(blk),
                    latex=blk.latex,
                )
            )
            if ruled_active and ruled_pitch > 0:
                cursor_y += req_h
            else:  # the same space as below a paragraph, even if the next formula is pulled up
                leading = max(0.0, _compute_pitch(base_font) - base_font * char_sy)
                lowest = f_y0 + f_h + 0.1 * base_font - min(0.0, f_offset)
                cursor_y = max(cursor_y + req_h + leading + para_gap, lowest)
            _record_fb(fb_before, sel_before, cur_page)
            continue

        # 2. Table Block
        if blk.type == "table" and blk.table is not None:
            sel_before = selector
            fb_before = dict(sel_before.fallback_counts)
            t_y0 = _skip_float_vertical(cur_page.page_index, cursor_y, 24.0)
            tx0, t_eff_w = _resolve_table_geometry(blk.table, config.table, x0, content_w)
            t_missing: list[MissingGlyphBox] = []
            t_strokes, t_h = render_table(
                blk.table,
                x0_mm=tx0,
                y0_mm=t_y0,
                width_mm=t_eff_w,
                max_height_mm=None,
                selector=selector,
                config=config,
                block_id=blk.block_id,
                page_index=cur_page.page_index,
                units_per_em=units_per_em,
                baseline_u=baseline_u,
                font_size_mm=base_font,
                char_scale_x=char_sx,
                char_scale_y=char_sy,
                missing_out=t_missing,
            )
            shifted_y0 = _skip_float_vertical(cur_page.page_index, t_y0, t_h)
            if shifted_y0 > t_y0 + 0.5:
                t_y0 = shifted_y0
                fb_re = dict(selector.fallback_counts)
                t_missing = []
                t_strokes, t_h = render_table(
                    blk.table,
                    x0_mm=tx0,
                    y0_mm=t_y0,
                    width_mm=t_eff_w,
                    max_height_mm=None,
                    selector=selector,
                    config=config,
                    block_id=blk.block_id,
                    page_index=cur_page.page_index,
                    units_per_em=units_per_em,
                    baseline_u=baseline_u,
                    font_size_mm=base_font,
                    char_scale_x=char_sx,
                    char_scale_y=char_sy,
                    missing_out=t_missing,
                )
                fb_before = fb_re
            cursor_y = t_y0
            if cursor_y + t_h > y_bottom and cursor_y > y_top + 1.0:
                old_page = cur_page
                _new_page()
                tx0, t_eff_w = _resolve_table_geometry(blk.table, config.table, x0, content_w)
                cursor_y = _skip_float_vertical(cur_page.page_index, cursor_y, t_h)
                fb_new_before = dict(selector.fallback_counts)
                t_missing = []
                t_strokes, t_h = render_table(
                    blk.table,
                    x0_mm=tx0,
                    y0_mm=cursor_y,
                    width_mm=t_eff_w,
                    max_height_mm=None,
                    selector=selector,
                    config=config,
                    block_id=blk.block_id,
                    page_index=cur_page.page_index,
                    units_per_em=units_per_em,
                    baseline_u=baseline_u,
                    font_size_mm=base_font,
                    char_scale_x=char_sx,
                    char_scale_y=char_sy,
                    missing_out=t_missing,
                )
                if selector is sel_before:
                    merge_counts(cur_page.fallback_counts, diff_counts(fb_new_before, selector.fallback_counts))
                else:
                    _record_fb(fb_before, sel_before, old_page)
                    _record_fb(fb_new_before, selector, cur_page)
            else:
                _record_fb(fb_before, sel_before, cur_page)

            cur_page.missing_glyphs.extend(t_missing)
            cur_page.strokes.extend(t_strokes)
            cur_page.placed_blocks.append(
                PlacedBlockBox(
                    block_id=blk.block_id,
                    block_type="table",
                    page_index=cur_page.page_index,
                    bbox_mm=[round(tx0, 2), round(cursor_y, 2), round(tx0 + t_eff_w, 2), round(cursor_y + t_h, 2)],
                    label=f"表格 · {blk.table.rows}×{blk.table.cols}",
                )
            )
            cursor_y += t_h + para_gap + 2.0
            continue

        # 3. Inline Chart / Figure Block
        if blk.type in {"chart", "figure"} and (blk.chart is not None or blk.image_path):
            chart_obj = blk.chart
            if chart_obj is None and blk.image_path:
                chart_obj = ChartData(chart_type="raster", image_path=blk.image_path)
            if chart_obj is not None:
                eff_mode = getattr(blk, "image_render_mode", None) or config.chart.image_render_mode
                draw_w, draw_h = _compute_inline_figure_size(blk, content_w, max(20.0, y_bottom - y_top))

                need_page_break = cursor_y + draw_h > y_bottom
                if not need_page_break and config.chart.keep_caption_with_figure and cursor_y > y_top + 1.0:
                    next_blk = flow_blocks[b_idx + 1] if b_idx + 1 < len(flow_blocks) else None
                    if _is_figure_caption_for_neighbor(next_blk, blk):
                        cap_start_y = cursor_y + draw_h + para_gap + 2.0
                        cap_end_y = _estimate_next_text_block_end_y(
                            next_blk, cap_start_y, include_after_gap=False
                        )
                        fresh_end_y = _estimate_next_text_block_end_y(
                            next_blk, y_top + draw_h + para_gap + 2.0, include_after_gap=False
                        )
                        if cap_end_y > y_bottom and fresh_end_y <= y_bottom:
                            need_page_break = True

                if need_page_break and cursor_y > y_top + 1.0:
                    _new_page()
                    draw_w, draw_h = _compute_inline_figure_size(blk, content_w, max(20.0, y_bottom - y_top))

                align_mode = getattr(blk, "image_align", "center")
                if align_mode == "left":
                    ix0 = x0
                elif align_mode == "right":
                    ix0 = x0 + max(0.0, content_w - draw_w)
                else:
                    ix0 = x0 + max(0.0, 0.5 * (content_w - draw_w))

                sel_before = selector
                fb_before = dict(sel_before.fallback_counts)
                cbbox = [round(ix0, 2), round(cursor_y, 2), round(ix0 + draw_w, 2), round(min(y_bottom, cursor_y + draw_h), 2)]
                c_strokes = render_chart(
                    chart_obj,
                    bbox_mm=cbbox,
                    selector=selector,
                    config=config,
                    block_id=blk.block_id,
                    page_index=cur_page.page_index,
                    units_per_em=units_per_em,
                    baseline_u=baseline_u,
                    render_mode=eff_mode,
                    missing_out=cur_page.missing_glyphs,
                )
                cur_page.strokes.extend(c_strokes)
                cur_page.placed_blocks.append(
                    PlacedBlockBox(
                        block_id=blk.block_id,
                        block_type=blk.type,
                        page_index=cur_page.page_index,
                        bbox_mm=cbbox,
                        label=f"{'图表' if blk.type == 'chart' else '插图'} · {getattr(blk, 'asset_name', None) or blk.block_id}",
                        placement="inline",
                        render_mode=eff_mode,
                    )
                )
                cursor_y = cbbox[3] + para_gap + 2.0
                _record_fb(fb_before, sel_before, cur_page)
            continue

        # 4. Textual blocks (heading, paragraph, list_item, caption)
        if not blk.inlines:
            continue

        blk_font, blk_align, indent_mm, left_offset, before_gap, after_gap = _block_font_and_layout(blk)
        avail_w = max(20.0, content_w - left_offset)
        sel_shape = selector
        fb_shape_before = dict(sel_shape.fallback_counts)
        shape_rng = scope_rng(config.perturb.seed, "shape", blk.block_id)
        atoms = shape_inlines(
            blk.inlines,
            selector,
            font_size_mm=blk_font,
            char_spacing=char_spacing,
            formula_scale=config.formula.scale,
            max_width_mm=avail_w,
            perturb_cfg=config.perturb,
            rng=shape_rng,
            units_per_em=units_per_em,
            baseline_u=baseline_u,
            grid_pitch_mm=grid_pitch if blk.type == "paragraph" else None,
            inner_row_spacing=config.formula.inner_row_spacing,
            char_scale_x=char_sx,
            pinyin=_pinyin_setter(blk, selector, blk_font),
        )
        _record_fb(fb_shape_before, sel_shape, cur_page)
        lines = break_atoms_into_lines(
            atoms,
            line_width_mm=avail_w,
            first_line_indent_mm=indent_mm,
            font_size_mm=blk_font,
        )
        if not lines:
            continue

        need_pre_break = False
        if blk.type == "heading" and (cursor_y + before_gap + base_pitch * 2.2) > y_bottom and cursor_y > y_top + 1.0:
            need_pre_break = True
        elif cursor_y > y_top + 1.0:
            next_blk = flow_blocks[b_idx + 1] if b_idx + 1 < len(flow_blocks) else None
            prev_blk = flow_blocks[b_idx - 1] if b_idx > 0 else None
            blk_pitch_est = _compute_pitch(blk_font)
            cap_end_y = _estimate_text_lines_end_y(
                lines,
                blk_font,
                blk_pitch_est,
                max(y_top, cursor_y + before_gap),
                after_gap,
                include_after_gap=True,
            )
            cap_end_from_top = _estimate_text_lines_end_y(
                lines,
                blk_font,
                blk_pitch_est,
                y_top,
                after_gap,
                include_after_gap=True,
            )
            if config.table.keep_caption_with_table and _is_table_caption_for_next(blk, next_blk):
                _, t_eff_w = _resolve_table_geometry(next_blk.table, config.table, x0, content_w)
                t_h = measure_table_height(
                    next_blk.table,
                    width_mm=t_eff_w,
                    max_height_mm=None,
                    selector=selector,
                    config=config,
                    block_id=next_blk.block_id,
                    units_per_em=units_per_em,
                    baseline_u=baseline_u,
                    font_size_mm=base_font,
                    char_scale_x=char_sx,
                    char_scale_y=char_sy,
                )
                t_y0 = _skip_float_vertical(cur_page.page_index, cap_end_y, 24.0)
                shifted_t_y0 = _skip_float_vertical(cur_page.page_index, t_y0, t_h)
                if shifted_t_y0 > t_y0 + 0.5:
                    t_y0 = shifted_t_y0
                if t_y0 + t_h > y_bottom and cap_end_from_top + t_h <= y_bottom:
                    need_pre_break = True
            elif (
                config.chart.keep_caption_with_figure
                and (prev_blk is None or prev_blk.type not in {"chart", "figure"})
                and _is_figure_caption_for_neighbor(blk, next_blk)
            ):
                _, fig_h = _compute_inline_figure_size(next_blk, content_w, max(20.0, y_bottom - y_top))
                if cap_end_y + fig_h > y_bottom and cap_end_from_top + fig_h <= y_bottom:
                    need_pre_break = True

        if need_pre_break:
            prev_shape_w = avail_w
            prev_blk_font = blk_font
            _new_page()
            before_gap = 0.0
            blk_font, blk_align, indent_mm, left_offset, _, after_gap = _block_font_and_layout(blk)
            avail_w = max(20.0, content_w - left_offset)
            if abs(avail_w - prev_shape_w) > 1.0 or abs(blk_font - prev_blk_font) > 0.05:
                sel_reshape = selector
                fb_reshape_before = dict(sel_reshape.fallback_counts)
                reshape_rng = scope_rng(config.perturb.seed, "shape", blk.block_id, cur_page.page_index)
                atoms = shape_inlines(
                    blk.inlines,
                    selector,
                    font_size_mm=blk_font,
                    char_spacing=char_spacing,
                    formula_scale=config.formula.scale,
                    max_width_mm=avail_w,
                    perturb_cfg=config.perturb,
                    rng=reshape_rng,
                    units_per_em=units_per_em,
                    baseline_u=baseline_u,
                    grid_pitch_mm=grid_pitch if blk.type == "paragraph" else None,
                    inner_row_spacing=config.formula.inner_row_spacing,
                    char_scale_x=char_sx,
                    pinyin=_pinyin_setter(blk, selector, blk_font),
                )
                _record_fb(fb_reshape_before, sel_reshape, cur_page)
                lines = break_atoms_into_lines(
                    atoms,
                    line_width_mm=avail_w,
                    first_line_indent_mm=indent_mm,
                    font_size_mm=blk_font,
                )
                if not lines:
                    continue

        cursor_y = max(y_top, cursor_y + before_gap)
        blk_pitch = _compute_pitch(blk_font)

        f_gap = float(config.formula.line_spacing_mm)
        l_idx = 0
        current_break_w = avail_w
        blk_span_y0: float | None = None
        blk_span_y1: float | None = None
        blk_span_x0: float = x0 + left_offset
        blk_span_x1: float = x0 + left_offset + avail_w
        obstacle_skips = 0

        def _flush_text_box() -> None:
            nonlocal blk_span_y0, blk_span_y1
            if blk_span_y0 is not None and blk_span_y1 is not None:
                cur_page.placed_blocks.append(
                    PlacedBlockBox(
                        block_id=blk.block_id,
                        block_type=blk.type,
                        page_index=cur_page.page_index,
                        bbox_mm=[round(blk_span_x0, 2), round(blk_span_y0, 2), round(blk_span_x1, 2), round(blk_span_y1, 2)],
                        label=build_block_box_label(blk),
                    )
                )
            blk_span_y0 = None
            blk_span_y1 = None

        while l_idx < len(lines):
            ln = lines[l_idx]
            has_inline_math, need_h = compute_line_need_height(ln, blk_font, blk_pitch, f_gap)

            eff_x0, wrap_w, jump_y = _resolve_wrap_band(
                cur_page.page_index,
                x0 + left_offset,
                avail_w,
                cursor_y,
                cursor_y + need_h,
            )
            if jump_y is not None and jump_y > cursor_y and obstacle_skips < 12:
                obstacle_skips += 1
                cursor_y = jump_y
                if cursor_y + need_h <= y_bottom or cursor_y <= y_top + 1.0:
                    continue

            broke_to_new_page = False
            if ruled_active and ruled_pitch > 0:
                slot_top, step_h = compute_ruled_line_slot(
                    cursor_y, y_top, need_h, ruled_pitch, has_inline_math=has_inline_math, f_gap=f_gap
                )
                if slot_top + step_h > y_bottom + 0.05 and cursor_y > y_top + 1.0:
                    broke_to_new_page = True
            else:
                if cursor_y + need_h > y_bottom + 0.05 and cursor_y > y_top + 1.0:
                    broke_to_new_page = True

            if broke_to_new_page:
                _flush_text_box()
                prev_avail_w = current_break_w
                prev_font = blk_font
                _new_page()
                blk_font, blk_align, _, left_offset, _, after_gap = _block_font_and_layout(blk)
                avail_w = max(20.0, content_w - left_offset)
                blk_pitch = _compute_pitch(blk_font)
                blk_span_x0 = x0 + left_offset
                blk_span_x1 = x0 + left_offset + avail_w
                eff_x0, wrap_w, _ = _resolve_wrap_band(
                    cur_page.page_index,
                    x0 + left_offset,
                    avail_w,
                    cursor_y,
                    cursor_y + blk_pitch,
                )
                if abs(wrap_w - prev_avail_w) > 1.0 or abs(blk_font - prev_font) > 0.05:
                    rem_atoms = _collect_remaining_atoms(lines[l_idx:])
                    lines = break_atoms_into_lines(
                        rem_atoms,
                        line_width_mm=wrap_w,
                        first_line_indent_mm=0.0,
                        font_size_mm=blk_font,
                    )
                    current_break_w = wrap_w
                    l_idx = 0
                    if not lines:
                        break
                    ln = lines[0]
                    has_inline_math, need_h = compute_line_need_height(ln, blk_font, blk_pitch, f_gap)
            elif abs(wrap_w - current_break_w) > 1.5:
                rem_atoms = _collect_remaining_atoms(lines[l_idx:])
                lines = break_atoms_into_lines(
                    rem_atoms,
                    line_width_mm=wrap_w,
                    first_line_indent_mm=indent_mm if (l_idx == 0 and blk_span_y0 is None) else 0.0,
                    font_size_mm=blk_font,
                )
                current_break_w = wrap_w
                l_idx = 0
                if not lines:
                    break
                ln = lines[0]
                has_inline_math, need_h = compute_line_need_height(ln, blk_font, blk_pitch, f_gap)

            if ruled_active and ruled_pitch > 0:
                slot_top, step_h = compute_ruled_line_slot(
                    cursor_y, y_top, need_h, ruled_pitch, has_inline_math=has_inline_math, f_gap=f_gap
                )
                baseline_y = slot_top + step_h - 0.15 * ruled_pitch
                line_top_y = slot_top
                next_y = slot_top + step_h
            else:
                if has_inline_math and f_gap < 0:
                    baseline_y = cursor_y + max(blk_font * 0.78, ln.ascent_mm + f_gap * 0.35)
                else:
                    baseline_y = cursor_y + max(ln.ascent_mm, blk_font * 0.82) * char_sy
                    if ln.pinyin_style is not None:
                        above = ln.pinyin_style.band_mm + ln.pinyin_style.gap_mm
                        baseline_y = max(baseline_y, cursor_y + above + blk_font * 0.82 * char_sy)
                line_top_y = cursor_y
                next_y = cursor_y + need_h

            sel_line = selector
            fb_line_before = dict(sel_line.fallback_counts)
            inline_math_boxes: list[tuple[int | None, str, list[float]]] = []
            emitted = emit_shaped_line(
                ln,
                x0_mm=eff_x0,
                baseline_y_mm=baseline_y,
                line_width_mm=wrap_w,
                font_size_mm=blk_font,
                char_spacing=char_spacing,
                align=blk_align,
                perturb_cfg=config.perturb,
                seed=config.perturb.seed,
                scope_key=(cur_page.page_index, line_counter, blk.block_id, l_idx),
                block_id=blk.block_id,
                kind="text",
                units_per_em=units_per_em,
                baseline_u=baseline_u,
                selector=selector,
                grid_pitch_mm=grid_pitch if blk.type == "paragraph" else None,
                char_scale_x=char_sx,
                char_scale_y=char_sy,
                math_boxes_out=inline_math_boxes,
                missing_out=cur_page.missing_glyphs,
                page_index=cur_page.page_index,
                source_kind="text",
                emphasis=config.emphasis,
            )
            cur_page.strokes.extend(emitted)
            for m_idx, m_tex, m_box in inline_math_boxes:
                cur_page.placed_blocks.append(
                    PlacedBlockBox(
                        block_id=blk.block_id,
                        block_type="formula_inline",
                        page_index=cur_page.page_index,
                        bbox_mm=m_box,
                        label="行内公式",
                        latex=m_tex,
                        inline_index=m_idx,
                    )
                )
            if blk_span_y0 is None:
                blk_span_y0 = line_top_y
            blk_span_y1 = next_y
            _record_fb(fb_line_before, sel_line, cur_page)
            cursor_y = next_y
            line_counter += 1
            l_idx += 1

        _flush_text_box()
        if ruled_active and ruled_pitch > 0:
            slots_gap = max(0, round(after_gap / ruled_pitch))
            cursor_y += slots_gap * ruled_pitch
        else:
            cursor_y = max(y_top, cursor_y + after_gap)

    max_field_page = max_explicit_region_page(config.regions)
    max_float_page = max(float_images_by_page.keys(), default=0)
    target_last_page = max(max_field_page, max_float_page)
    while len(pages) <= target_last_page:
        cur_page = _ReflowPageBuf(page_index=len(pages))
        pages.append(cur_page)
        _activate_page_rule(cur_page)

    composed: list[ComposedPage] = []
    for pbuf in pages:
        p_rule = resolve_page_rule(pbuf.page_index, config)

        # Render floating images placed onto this page
        for fl_blk in float_images_by_page.get(pbuf.page_index, []):
            fl_box = [round(float(v), 2) for v in fl_blk.float_box_mm]
            eff_mode = getattr(fl_blk, "image_render_mode", None) or config.chart.image_render_mode
            chart_obj = fl_blk.chart
            if chart_obj is None and fl_blk.image_path:
                chart_obj = ChartData(chart_type="raster", image_path=fl_blk.image_path)
            if chart_obj is not None:
                fl_sel, fl_upm, fl_base_u, _ = get_selector(p_rule.writer_id)
                fb_fl_before = dict(fl_sel.fallback_counts)
                c_strokes = render_chart(
                    chart_obj,
                    bbox_mm=fl_box,
                    selector=fl_sel,
                    config=config,
                    block_id=fl_blk.block_id,
                    page_index=pbuf.page_index,
                    units_per_em=fl_upm,
                    baseline_u=fl_base_u,
                    render_mode=eff_mode,
                    missing_out=pbuf.missing_glyphs,
                )
                pbuf.strokes.extend(c_strokes)
                merge_counts(pbuf.fallback_counts, diff_counts(fb_fl_before, fl_sel.fallback_counts))
            pbuf.placed_blocks.append(
                PlacedBlockBox(
                    block_id=fl_blk.block_id,
                    block_type=fl_blk.type,
                    page_index=pbuf.page_index,
                    bbox_mm=fl_box,
                    label=f"{'图表' if fl_blk.type == 'chart' else '插图'} · {getattr(fl_blk, 'asset_name', None) or fl_blk.block_id}",
                    placement="float",
                    render_mode=eff_mode,
                )
            )

        field_regions = sorted(
            [
                r
                for r in config.regions
                if r.writes_something and matches_page_scope(r.page_scope, pbuf.page_index)
            ],
            key=lambda r: (r.order, r.y_mm, r.x_mm),
        )
        field_strokes: list[EmittedStroke] = []
        for fr in field_regions:
            fs, f_fb = compose_field_region(
                fr,
                pbuf.page_index,
                p_rule,
                get_selector,
                config,
                missing_out=pbuf.missing_glyphs,
                fits_out=fits_out,
                drawing_resolver=drawing_resolver,
            )
            field_strokes.extend(fs)
            merge_counts(pbuf.fallback_counts, f_fb)

        page_fb_counts = count_missing_chars(pbuf.missing_glyphs)
        composed.append(
            finalize_page(
                pbuf.page_index,
                page_w,
                page_h,
                field_strokes + pbuf.strokes,
                page_fb_counts,
                applied_rule_label=pbuf.applied_rule_label,
                background_id=pbuf.background_id,
                background_opacity=pbuf.background_opacity,
                writer_id=pbuf.writer_id,
                placed_blocks=pbuf.placed_blocks,
                missing_glyphs=pbuf.missing_glyphs,
            )
        )
    return composed
