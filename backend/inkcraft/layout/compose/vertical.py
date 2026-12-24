"""Vertical reflow: characters run top to bottom, columns and pages fill from right to left.

Text and formulas follow the columns (formulas are rotated 90° clockwise). Tables, charts and figures
stay upright at the top of the page and later columns continue below them. Positioned `field`
regions are form fields and keep their horizontal text.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
import math
from types import SimpleNamespace

import numpy as np

from inkcraft.api.schemas import (
    ComposedPage,
    LayoutConfig,
    MarginsMM,
    MissingGlyphBox,
    PlacedBlockBox,
    WritingRegion,
)
from inkcraft.docparse.docir import ChartData, DocIR
from inkcraft.docparse.inline_math import is_symbol_def_block
from inkcraft.layout.chart_renderer import render_chart
from inkcraft.layout.compose.finalize import finalize_page
from inkcraft.layout.compose.reflow_helpers import (
    ReflowPageBuf,
    compute_inline_figure_size,
    is_figure_caption_for_neighbor,
    is_table_caption_for_next,
    resolve_table_geometry,
    resolve_wrap_band_for_obstacles,
    skip_float_vertical_for_obstacles,
)
from inkcraft.layout.compose.regions import RegionFit, compose_field_region
from inkcraft.layout.compose.rules import (
    SKIP_IN_REFLOW,
    ComposeProgressCB,
    DrawingResolver,
    SelectorGetter,
    build_block_box_label,
    compute_effective_line_pitch_mm,
    count_missing_chars,
    matches_page_scope,
    max_explicit_region_page,
    resolve_page_rule,
    resolve_page_size,
    resolve_writing_area_typography,
)
from inkcraft.layout.math_typesetter import MathLayout, translate_math_missing, translate_math_strokes, typeset_math
from inkcraft.layout.perturb import scope_rng
from inkcraft.layout.shaper import EmittedStroke, shape_inlines
from inkcraft.layout.table_renderer import measure_table_height, render_table
from inkcraft.layout.vertical_text import (
    Box,
    ColumnAtom,
    ColumnStyle,
    clamp_strokes,
    column_cross_extents,
    column_rule_strokes,
    emit_column,
    math_missing_box,
    measure_atoms,
    orient_atoms,
    page_box,
    take_column,
    to_page,
)

_HEADING_SCALE = {1: 1.32, 2: 1.16, 3: 1.08}


def _first(*values):
    return next((v for v in values if v is not None), None)


def _is_float_image(blk) -> bool:
    return bool(
        blk.type in {"chart", "figure"}
        and blk.placement == "float"
        and blk.float_box_mm
        and len(blk.float_box_mm) == 4
        and (blk.chart is not None or blk.image_path)
    )


def _chart_of(blk) -> ChartData:
    return blk.chart if blk.chart is not None else ChartData(chart_type="raster", image_path=blk.image_path)


def _figure_box(blk, page_index: int, bbox: list[float], placement: str, mode: str) -> PlacedBlockBox:
    return PlacedBlockBox(
        block_id=blk.block_id,
        block_type=blk.type,
        page_index=page_index,
        bbox_mm=bbox,
        label=f"{'图表' if blk.type == 'chart' else '插图'} · {blk.asset_name or blk.block_id}",
        placement=placement,  # type: ignore[arg-type]
        render_mode=mode,
    )


@dataclass(frozen=True, slots=True)
class _BlockStyle:
    font_mm: float
    align: str
    indent_mm: float
    offset_mm: float  # lowers the whole block, like a left indent in horizontal text
    before_mm: float
    after_mm: float


@dataclass(frozen=True, slots=True)
class _Slot:
    """Free column: `v0` is its distance from the right edge of the writing area."""

    v0: float
    step: float
    top: float
    length: float


class _VerticalFlow:
    def __init__(self, get_selector: SelectorGetter, config: LayoutConfig, floats: dict[int, list]) -> None:
        self.get_selector = get_selector
        self.config = config
        self.floats = floats
        self.page_w, self.page_h = resolve_page_size(config)
        self.sx = float(config.text.char_scale_x)
        self.sy = float(config.text.char_scale_y)
        self.pages: list[ReflowPageBuf] = []
        self.epoch = 0  # changes with every new page or frame
        self.column_no = 0
        self.add_page()

    # -- pages and frames ---------------------------------------------------------------------

    def add_page(self) -> None:
        cfg = self.config
        self.page = ReflowPageBuf(page_index=len(self.pages))
        self.pages.append(self.page)
        idx = self.page.page_index
        self.rule = resolve_page_rule(idx, cfg)
        self.margins: MarginsMM = _first(self.rule.margins_mm, cfg.page.margins_mm)
        self.ruled = _first(self.rule.ruled, cfg.text.ruled)
        self.page.applied_rule_label = self.rule.label
        self.page.background_id = self.rule.background_id
        self.page.background_opacity = float(self.rule.background_opacity)
        self.obstacles = [self._obstacle(b.float_box_mm) for b in self.floats.get(idx, [])]
        frames = [
            r for r in cfg.regions if r.enabled and r.role == "body" and matches_page_scope(r.page_scope, idx)
        ]
        self.frames: list[WritingRegion | None] = [
            *sorted(frames, key=lambda r: (r.order, -(r.x_mm + r.width_mm), r.y_mm))
        ] or [None]
        self._enter_frame(0)
        if self.ruled.draw and self.ruled.style != "none":
            self.page.strokes.extend(
                column_rule_strokes(
                    self._area(None),
                    self.ruled,
                    pitch_mm=self.rule_pitch,
                    cell_mm=self.cell,
                    rng=scope_rng(cfg.perturb.seed, "ruled", idx),
                )
            )

    def _area(self, frame: WritingRegion | None) -> Box:
        if frame is None:
            m = self.margins
            x0, y0, x1, y1 = m.left, m.top, self.page_w - m.right, self.page_h - m.bottom
        else:
            x0, y0 = frame.x_mm, frame.y_mm
            x1, y1 = x0 + frame.width_mm, y0 + frame.height_mm
        # Nothing may leave the paper, whatever the margins say.
        x0, y0 = min(max(0.0, x0), self.page_w - 4.0), min(max(0.0, y0), self.page_h - 4.0)
        x1, y1 = min(self.page_w, max(x1, x0 + 4.0)), min(self.page_h, max(y1, y0 + 4.0))
        return x0, y0, x1, y1

    def _enter_frame(self, idx: int) -> None:
        cfg, rule = self.config.text, self.rule
        self.epoch += 1
        self.frame_idx = idx
        fr = self.frames[idx]
        self.area = self._area(fr)
        x0, self.top, self.right, y1 = self.area
        self.width, self.length = self.right - x0, y1 - self.top
        self.v = 0.0

        def pick(name: str, page_rule: bool = True):
            return _first(
                getattr(fr, name) if fr is not None else None,
                getattr(rule, name) if page_rule else None,
                getattr(cfg, name),
            )

        # `lines_per_page` counts columns here, shared by all frames of the page unless a frame sets its own.
        columns_across = self.width
        if fr is not None and fr.lines_per_page is None:
            columns_across = sum(f.width_mm for f in self.frames if f is not None)
        self.selector, self.upm, self.base_u, self.page.writer_id = self.get_selector(_pick_writer(fr, rule))
        res = resolve_writing_area_typography(
            area_w_mm=self.length,
            area_h_mm=self.width,
            font_size_mm=float(pick("font_size_mm")),
            line_spacing=float(pick("line_spacing")),
            line_spacing_mm=pick("line_spacing_mm"),
            char_spacing=float(pick("char_spacing", page_rule=False)),
            char_scale_x=self.sy,
            char_scale_y=self.sx,
            ruled_style=self.ruled.style,
            ruled_pitch_mm=float(self.ruled.pitch_mm),
            lines_per_page=pick("lines_per_page"),
            chars_per_line=pick("chars_per_line"),
            auto_font_size=bool(pick("auto_font_size")),
            auto_font_ratio=float(cfg.auto_font_ratio),
            lpp_reference_h_mm=columns_across,
        )
        self.font = res.font_size_mm
        self.line_spacing = float(pick("line_spacing"))
        self.line_spacing_mm = res.line_spacing_mm
        self.char_spacing = res.char_spacing
        self.rule_pitch = res.ruled_pitch_mm
        self.cell = res.grid_col_pitch_mm
        self.para_gap = float(pick("paragraph_spacing_mm"))
        self.is_ruled = self.ruled.style != "none"

    def next_page(self) -> None:
        if self.frame_idx + 1 < len(self.frames):
            self._enter_frame(self.frame_idx + 1)
        else:
            self.add_page()

    @property
    def at_start(self) -> bool:
        return self.v <= 0.5

    @staticmethod
    def _obstacle(box: list[float]) -> SimpleNamespace:
        x0, y0, x1, y1 = (float(v) for v in box)
        return SimpleNamespace(float_box_mm=[y0, -x1, y1, -x0])  # column space

    # -- columns ------------------------------------------------------------------------------

    def _pitch(self, font_mm: float) -> float:
        return compute_effective_line_pitch_mm(font_mm, self.line_spacing, self.line_spacing_mm, self.sx)

    def _step(self, need_mm: float, font_mm: float) -> float:
        """Distance to the next column; on ruled paper always a whole number of rules."""
        if not self.is_ruled:
            return max(need_mm, self._pitch(font_mm))
        p = self.rule_pitch
        return p * max(1, math.ceil((need_mm - 1e-4) / p), math.ceil((self._pitch(self.font) - 1e-4) / p))

    def find_slot(self, need_mm: float, font_mm: float, offset_mm: float = 0.0) -> _Slot:
        """Next free column at least `need_mm` wide, turning the page when the writing area is full."""
        for _ in range(1000):
            step = self._step(need_mm, font_mm)
            v0 = self.v
            if self.is_ruled:
                v0 = self.rule_pitch * math.ceil((self.v - 0.1) / self.rule_pitch)
                needed = max(self.rule_pitch, need_mm)
            else:
                needed = 0.5 * (step + need_mm)  # text is centered; the outer half of the gap may be cut off
            if v0 + needed > self.width + 0.05 and v0 > 0.5:
                self.next_page()
                continue
            offset = min(offset_mm, 0.5 * self.length)
            top, length, blocked = resolve_wrap_band_for_obstacles(
                self.obstacles, self.top + offset, self.length - offset, v0 - self.right, v0 + step - self.right
            )
            if blocked is not None:
                self.v = max(self.v + 0.1, blocked + self.right)
                continue
            return _Slot(v0, step, top, min(length, self.top + self.length - top))
        raise RuntimeError("no free column found")

    def block_style(self, blk) -> _BlockStyle:
        text = self.config.text
        font, align, gap = self.font, text.align, self.para_gap
        cell = self.cell if self.cell is not None else font * self.sy
        indent = offset = before = 0.0
        if blk.type == "heading":
            font = min(24.0, font * _HEADING_SCALE.get(blk.level, 1.04))
            if self.is_ruled:  # keep headings between two rules
                font = max(self.font, min(font, 0.92 * self.rule_pitch / self.sx))
            align = "center" if blk.level == 1 else "left"
            before = 0.0 if self.at_start else gap * 0.8
            gap *= 0.9
        elif blk.type == "paragraph":
            if is_symbol_def_block(blk):
                offset = max(2.0, float(text.first_line_indent_chars)) * cell
                align = "left"
                gap *= 0.65
            else:
                indent = float(text.first_line_indent_chars) * cell
        elif blk.type == "list_item":
            offset = 1.1 * font
            align = "left"
            gap *= 0.5
        elif blk.type == "caption":
            font = max(min(3.5, font), 0.85 * font)
            align = "center"
            gap *= 0.7
        return _BlockStyle(font, align, indent, offset, before, gap)

    def _column_style(self, blk, bs: _BlockStyle, upm: float, base_u: float) -> ColumnStyle:
        return ColumnStyle(
            font_mm=bs.font_mm,
            scale_x=self.sx,
            scale_y=self.sy,
            char_spacing=self.char_spacing,
            cell_mm=self.cell if blk.type == "paragraph" else None,
            units_per_em=upm,
            baseline_u=base_u,
        )

    def _advance_gap(self, gap_mm: float) -> None:
        if self.is_ruled:
            gap_mm = self.rule_pitch * max(0, round(gap_mm / self.rule_pitch))
        self.v = max(0.0, self.v + gap_mm)

    # -- blocks -------------------------------------------------------------------------------

    def text_block(self, blk, next_blk) -> None:
        cfg = self.config
        bs = self.block_style(blk)
        selector, upm, base_u = self.selector, self.upm, self.base_u
        rng = scope_rng(cfg.perturb.seed, "shape", blk.block_id)
        shaped = shape_inlines(
            blk.inlines,
            selector,
            font_size_mm=bs.font_mm,
            char_spacing=self.char_spacing,
            formula_scale=cfg.formula.scale,
            max_width_mm=self.length,
            perturb_cfg=cfg.perturb,
            rng=rng,
            units_per_em=upm,
            baseline_u=base_u,
            inner_row_spacing=cfg.formula.inner_row_spacing,
            char_scale_x=self.sy,
        )
        atoms = orient_atoms(shaped, selector, rng)
        style = self._column_style(blk, bs, upm, base_u)
        measure_atoms(atoms, style, selector, max_length_mm=self.length)

        def restyle() -> None:
            nonlocal bs, style
            ratio = 1.0 / style.font_mm
            bs = self.block_style(blk)
            style = self._column_style(blk, bs, upm, base_u)
            measure_atoms(atoms, style, selector, max_length_mm=self.length, font_ratio=ratio * bs.font_mm)

        if not self.at_start and self._should_start_page(blk, next_blk, atoms, bs, style):
            self.next_page()
            restyle()
        self.v += bs.before_mm

        epoch = self.epoch
        span: Box | None = None
        i, col_no = 0, 0

        def flush_box(page: ReflowPageBuf) -> None:
            nonlocal span
            if span is not None:
                page.placed_blocks.append(
                    PlacedBlockBox(
                        block_id=blk.block_id,
                        block_type=blk.type,
                        page_index=page.page_index,
                        bbox_mm=[round(v, 2) for v in span],
                        label=build_block_box_label(blk),
                    )
                )
            span = None

        page = self.page
        while any(a.mode not in {"space", "break"} for a in atoms[i:]):
            need = style.cross_mm
            slot = self.find_slot(need, bs.font_mm, bs.offset_mm)
            if self.epoch == epoch:
                indent = min(bs.indent_mm, 0.5 * slot.length) if col_no == 0 else 0.0
                column, nxt = take_column(atoms, i, slot.length - indent, style)
                right, left = column_cross_extents(column.items, style)
                if right + left > need + 1e-6:  # an inline formula needs a wider column
                    need = right + left
                    slot = self.find_slot(need, bs.font_mm, bs.offset_mm)
                    if self.epoch == epoch:
                        column, nxt = take_column(atoms, i, slot.length - indent, style)
            if self.epoch != epoch:
                flush_box(page)
                epoch, page = self.epoch, self.page
                restyle()
                continue

            band = self.rule_pitch * max(1, math.ceil((need - 1e-4) / self.rule_pitch)) if self.is_ruled else slot.step
            axis_v = slot.v0 + 0.5 * (band - right - left) + right
            axis_x = max(self.area[0] + min(left, 0.5 * self.width), self.right - axis_v)
            bounds = self.area
            if self.is_ruled:
                bounds = (max(self.area[0], self.right - slot.v0 - band), self.area[1], self.right - slot.v0, self.area[3])
            math_boxes: list[tuple[int | None, str, list[float]]] = []
            self.page.strokes.extend(
                emit_column(
                    column,
                    axis_x_mm=axis_x,
                    top_mm=slot.top + indent,
                    length_mm=slot.length - indent,
                    bounds=bounds,
                    style=style,
                    align=bs.align,
                    perturb_cfg=cfg.perturb,
                    scope_key=(self.page.page_index, self.column_no, blk.block_id, col_no),
                    block_id=blk.block_id,
                    selector=selector,
                    page_index=self.page.page_index,
                    missing_out=self.page.missing_glyphs,
                    math_boxes_out=math_boxes,
                    emphasis=cfg.emphasis,
                )
            )
            self.page.placed_blocks.extend(
                PlacedBlockBox(
                    block_id=blk.block_id,
                    block_type="formula_inline",
                    page_index=self.page.page_index,
                    bbox_mm=box,
                    label="行内公式",
                    latex=latex,
                    inline_index=inline_idx,
                )
                for inline_idx, latex, box in math_boxes
            )
            x1 = self.right - slot.v0
            cur = (max(self.area[0], x1 - slot.step), slot.top, x1, slot.top + slot.length)
            span = cur if span is None else (
                min(span[0], cur[0]), min(span[1], cur[1]), max(span[2], cur[2]), max(span[3], cur[3])
            )
            self.v = slot.v0 + slot.step
            self.column_no += 1
            col_no += 1
            i = nxt
        flush_box(self.page)
        self._advance_gap(bs.after_mm)

    def _should_start_page(
        self, blk, next_blk, atoms: list[ColumnAtom], bs: _BlockStyle, style: ColumnStyle
    ) -> bool:
        """Keep a heading with the following column, and a caption with the table or figure it introduces."""
        cfg = self.config
        follower = shared = 0.0
        if blk.type == "heading" and next_blk is not None:
            follower = 0.5 * (self._step(self.font * self.sx, self.font) + self.font * self.sx)
        if cfg.table.keep_caption_with_table and is_table_caption_for_next(blk, next_blk):
            shared = resolve_table_geometry(next_blk.table, cfg.table, 0.0, self.width)[1]
        elif cfg.chart.keep_caption_with_figure and is_figure_caption_for_neighbor(blk, next_blk):
            shared = compute_inline_figure_size(next_blk, self.width, self.length)[0]
        if follower <= 0.0 and shared <= 0.0:
            return False
        sim, i, columns = list(atoms), 0, 0
        while any(a.mode not in {"space", "break"} for a in sim[i:]):
            indent = bs.indent_mm if columns == 0 else 0.0
            _, i = take_column(sim, i, max(style.font_mm, self.length - bs.offset_mm - indent), style)
            columns += 1
        own = bs.before_mm + columns * self._step(style.cross_mm, bs.font_mm) + bs.after_mm
        total = own + max(follower, self._beside_caption(shared, own))
        return self.v + total > self.width and total - bs.before_mm <= self.width

    def formula_block(self, blk) -> None:
        cfg = self.config
        for _ in range(3):  # a new page can bring another writer, font size or column length
            ml: MathLayout = typeset_math(
                blk.latex,
                self.selector,
                font_size_mm=self.font * 1.05,
                formula_scale=cfg.formula.scale,
                inner_row_spacing=cfg.formula.inner_row_spacing,
                display=True,
                perturb_cfg=cfg.perturb,
                rng=scope_rng(cfg.perturb.seed, "formula_block", blk.block_id),
                units_per_em=self.upm,
                baseline_u=self.base_u,
            )
            epoch = self.epoch
            scale = min(
                1.0,
                0.96 * self.length / max(1e-3, ml.width_mm),
                0.96 * self.width / max(1e-3, ml.total_height_mm),
            )
            gap = float(cfg.formula.line_spacing_mm)
            need = max(0.72 * self.font, ml.total_height_mm * scale + max(0.0, gap))
            slot = self.find_slot(need, self.font)
            if self.epoch == epoch:
                break
        scale = min(scale, 0.96 * slot.length / max(1e-3, ml.width_mm))
        height = ml.total_height_mm * scale
        band = slot.step if not self.is_ruled else self.rule_pitch * math.ceil((need - 1e-4) / self.rule_pitch)
        u0 = slot.top + 0.5 * (slot.length - ml.width_mm * scale)
        v0 = slot.v0 - self.right + max(0.0, 0.5 * (band - height))
        base_v = v0 + ml.height_mm * scale
        self.page.strokes.extend(
            clamp_strokes(
                [
                    EmittedStroke(pts=to_page(np.asarray(p)), kind="formula", block_id=blk.block_id)
                    for p in translate_math_strokes(ml, u0, base_v, scale=scale)
                ],
                self.area,
            )
        )
        self.page.missing_glyphs.extend(
            math_missing_box(ch, bb, blk.latex, self.page.page_index, blk.block_id, self.selector)
            for ch, bb in translate_math_missing(ml, u0, base_v, scale=scale)
            if ch and not ch.isspace()
        )
        self.page.placed_blocks.append(
            PlacedBlockBox(
                block_id=blk.block_id,
                block_type="formula_block",
                page_index=self.page.page_index,
                bbox_mm=page_box(u0, v0, u0 + ml.width_mm * scale, v0 + height),
                label=build_block_box_label(blk),
                latex=blk.latex,
            )
        )
        self.v = slot.v0 + slot.step

    def _beside_caption(self, width_mm: float, used_mm: float) -> float:
        """Width of a table or figure next to the caption before it, which it may make room for."""
        free = self.width - used_mm
        return min(width_mm, free) if free >= 0.7 * width_mm else width_mm

    def _reserve_upright(self, width_mm: float, beside_mm: float = 0.0) -> None:
        """Move to a page position with `width_mm` of free width (plus `beside_mm` for a caption)."""
        for _ in range(1000):
            v = skip_float_vertical_for_obstacles(self.obstacles, self.v - self.right, width_mm) + self.right
            if v <= 0.5 or v + min(width_mm + beside_mm, self.width) <= self.width + 0.05:
                self.v = max(0.0, v)
                return
            self.next_page()
        raise RuntimeError("no free page found")

    def table_block(self, blk, prev_blk) -> None:
        cfg = self.config
        epoch = -1
        while epoch != self.epoch:
            epoch = self.epoch
            width = resolve_table_geometry(blk.table, cfg.table, 0.0, self.width)[1]
            if cfg.table.keep_caption_with_table and is_table_caption_for_next(prev_blk, blk):
                width = self._beside_caption(width, self.v)
            metrics = {
                "selector": self.selector,
                "config": cfg,
                "block_id": blk.block_id,
                "units_per_em": self.upm,
                "baseline_u": self.base_u,
                "font_size_mm": self.font,
                "char_scale_x": self.sx,
                "char_scale_y": self.sy,
            }
            height = measure_table_height(blk.table, width_mm=width, max_height_mm=None, **metrics)
            scale = min(1.0, self.width / width, self.length / max(1e-3, height))
            self._reserve_upright(width * scale)
        x0, y0 = self.right - self.v - width * scale, self.top
        missing: list[MissingGlyphBox] = []
        strokes, height = render_table(
            blk.table,
            x0_mm=x0,
            y0_mm=y0,
            width_mm=width,
            max_height_mm=None,
            page_index=self.page.page_index,
            missing_out=missing,
            **metrics,
        )
        scale = min(scale, self.length / max(1e-3, height))
        if scale < 1.0:
            origin = np.array([x0, y0])
            strokes = [replace(st, pts=(np.asarray(st.pts) - origin) * scale + origin) for st in strokes]
            missing = [
                m.model_copy(
                    update={
                        "bbox_mm": [
                            round(o + (v - o) * scale, 2) for v, o in zip(m.bbox_mm, (x0, y0, x0, y0))
                        ]
                    }
                )
                for m in missing
            ]
        bbox = [round(v, 2) for v in (x0, y0, x0 + width * scale, y0 + height * scale)]
        self.page.strokes.extend(clamp_strokes(strokes, self.area))
        self.page.missing_glyphs.extend(missing)
        self.page.placed_blocks.append(
            PlacedBlockBox(
                block_id=blk.block_id,
                block_type="table",
                page_index=self.page.page_index,
                bbox_mm=bbox,
                label=f"表格 · {blk.table.rows}×{blk.table.cols}",
            )
        )
        self.obstacles.append(self._obstacle(bbox))

    def figure_block(self, blk, prev_blk, next_blk) -> None:
        cfg = self.config
        epoch = -1
        while epoch != self.epoch:
            epoch = self.epoch
            width, height = compute_inline_figure_size(blk, self.width, self.length)
            free = self.width
            if cfg.chart.keep_caption_with_figure and is_figure_caption_for_neighbor(prev_blk, blk):
                free = self._beside_caption(width, self.v)
            scale = min(1.0, free / width, self.length / height)
            width, height = width * scale, height * scale
            beside = 0.0
            if (
                cfg.chart.keep_caption_with_figure
                and is_figure_caption_for_neighbor(next_blk, blk)
                and self.length - height < 24.0  # no room for the caption below the figure
            ):
                beside = self._step(self.font * self.sx, self.font) + 2.0
            self._reserve_upright(width, beside)
        slack = max(0.0, self.length - height)
        y0 = self.top + {"left": 0.0, "right": slack}.get(blk.image_align, 0.0)
        x1 = self.right - self.v
        bbox = [round(v, 2) for v in (x1 - width, y0, x1, y0 + height)]
        self._render_figure(blk, bbox, "inline", self.selector, self.upm, self.base_u, self.page, self.area)
        self.obstacles.append(self._obstacle(bbox))

    def _render_figure(
        self,
        blk,
        bbox: list[float],
        placement: str,
        selector,
        upm: float,
        base_u: float,
        page: ReflowPageBuf,
        area: Box,
    ) -> None:
        mode = blk.image_render_mode or self.config.chart.image_render_mode
        strokes = render_chart(
            _chart_of(blk),
            bbox_mm=bbox,
            selector=selector,
            config=self.config,
            block_id=blk.block_id,
            page_index=page.page_index,
            units_per_em=upm,
            baseline_u=base_u,
            render_mode=mode,
            missing_out=page.missing_glyphs,
        )
        page.strokes.extend(clamp_strokes(strokes, area))
        page.placed_blocks.append(_figure_box(blk, page.page_index, bbox, placement, mode))

    # -- finish -------------------------------------------------------------------------------

    def finish(
        self, fits_out: list[RegionFit] | None = None, drawing_resolver: DrawingResolver | None = None
    ) -> list[ComposedPage]:
        cfg = self.config
        last = max(max_explicit_region_page(cfg.regions), max(self.floats, default=0))
        while len(self.pages) <= last:
            self.add_page()
        composed: list[ComposedPage] = []
        for page in self.pages:
            idx = page.page_index
            rule = resolve_page_rule(idx, cfg)
            for blk in self.floats.get(idx, []):
                selector, upm, base_u, _ = self.get_selector(rule.writer_id)
                bbox = [round(float(v), 2) for v in blk.float_box_mm]
                paper = (0.0, 0.0, self.page_w, self.page_h)
                self._render_figure(blk, bbox, "float", selector, upm, base_u, page, paper)
            fields = [
                r
                for r in cfg.regions
                if r.writes_something and matches_page_scope(r.page_scope, idx)
            ]
            field_strokes: list[EmittedStroke] = []
            for region in sorted(fields, key=lambda r: (r.order, r.y_mm, r.x_mm)):
                strokes, _ = compose_field_region(
                    region,
                    idx,
                    rule,
                    self.get_selector,
                    cfg,
                    missing_out=page.missing_glyphs,
                    fits_out=fits_out,
                    drawing_resolver=drawing_resolver,
                )
                field_strokes.extend(strokes)
            composed.append(
                finalize_page(
                    idx,
                    self.page_w,
                    self.page_h,
                    field_strokes + page.strokes,
                    count_missing_chars(page.missing_glyphs),
                    applied_rule_label=page.applied_rule_label,
                    background_id=page.background_id,
                    background_opacity=page.background_opacity,
                    writer_id=page.writer_id,
                    placed_blocks=page.placed_blocks,
                    missing_glyphs=page.missing_glyphs,
                )
            )
        return composed


def _pick_writer(frame: WritingRegion | None, rule) -> str | None:
    return (frame.writer_id if frame is not None else None) or rule.writer_id


def compose_vertical(
    doc: DocIR,
    get_selector: SelectorGetter,
    config: LayoutConfig,
    progress_cb: ComposeProgressCB | None,
    fits_out: list[RegionFit] | None = None,
    drawing_resolver: DrawingResolver | None = None,
) -> list[ComposedPage]:
    """Compose a document in vertical columns, right to left."""
    blocks = [b for b in sorted(doc.blocks, key=lambda b: b.reading_order) if b.type not in SKIP_IN_REFLOW]
    floats: dict[int, list] = {}
    flow_blocks = []
    for blk in blocks:
        if _is_float_image(blk):
            floats.setdefault(max(0, int(blk.page_index or 0)), []).append(blk)
        else:
            flow_blocks.append(blk)

    flow = _VerticalFlow(get_selector, config, floats)
    total = max(1, len(flow_blocks))
    for idx, blk in enumerate(flow_blocks):
        if progress_cb is not None and (idx % 4 == 0 or idx == total - 1):
            progress_cb("compose", 0.05 + 0.85 * ((idx + 1) / total), f"正在竖排块 {idx + 1}/{total} ({blk.type})")
        prev_blk = flow_blocks[idx - 1] if idx > 0 else None
        next_blk = flow_blocks[idx + 1] if idx + 1 < len(flow_blocks) else None
        if blk.type == "formula_block" and blk.latex:
            flow.formula_block(blk)
        elif blk.type == "table" and blk.table is not None:
            flow.table_block(blk, prev_blk)
        elif blk.type in {"chart", "figure"} and (blk.chart is not None or blk.image_path):
            flow.figure_block(blk, prev_blk, next_blk)
        elif blk.inlines:
            flow.text_block(blk, next_blk)
    return flow.finish(fits_out, drawing_resolver)
