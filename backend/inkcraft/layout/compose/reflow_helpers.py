"""Stateless geometry, caption-detection, obstacle-wrapping, and ruled-slot helpers for Smart Reflow."""

from __future__ import annotations

from dataclasses import dataclass, field
import math
import re

from inkcraft.api.schemas import MissingGlyphBox, PlacedBlockBox, TableConfig
from inkcraft.docparse.docir import TableData
from inkcraft.layout.shaper import EmittedStroke, ShapedAtom, ShapedLine

_TABLE_CAPTION_TEXT_RE = re.compile(
    r"^(?:附?表\s*\d+|表\s*[一二三四五六七八九十\d]|Table\s*\d+)",
    re.IGNORECASE,
)
_FIGURE_CAPTION_TEXT_RE = re.compile(
    r"^(?:附?图\s*\d+|图\s*[一二三四五六七八九十\d]|Fig(?:ure)?\.?\s*\d+)",
    re.IGNORECASE,
)


def is_table_caption_for_next(blk, next_blk) -> bool:
    """Return True when `blk` is a table title/caption directly preceding a table block."""
    if blk is None or next_blk is None or next_blk.type != "table" or next_blk.table is None:
        return False
    if blk.type not in {"caption", "paragraph", "heading"} or not getattr(blk, "inlines", None):
        return False
    txt = blk.plain_text().strip()
    if not txt or len(txt) > 85:
        return False
    if blk.type == "caption" and not _FIGURE_CAPTION_TEXT_RE.match(txt):
        return True
    if _TABLE_CAPTION_TEXT_RE.match(txt):
        return True
    return (
        "\n" not in txt
        and len(txt) <= 36
        and not any(p in txt for p in "。！？；")
        and (txt.endswith("表") or txt.endswith(("表：", "表:")))
    )


def is_figure_caption_for_neighbor(blk, neighbor_blk) -> bool:
    """Return True when `blk` is a figure/chart caption directly adjacent to a figure/chart block."""
    if blk is None or neighbor_blk is None or neighbor_blk.type not in {"chart", "figure"}:
        return False
    if not (neighbor_blk.chart is not None or neighbor_blk.image_path):
        return False
    if blk.type not in {"caption", "paragraph", "heading"} or not getattr(blk, "inlines", None):
        return False
    txt = blk.plain_text().strip()
    if not txt or len(txt) > 85:
        return False
    if blk.type == "caption" and not _TABLE_CAPTION_TEXT_RE.match(txt):
        return True
    if _FIGURE_CAPTION_TEXT_RE.match(txt):
        return True
    return (
        "\n" not in txt
        and len(txt) <= 36
        and not any(p in txt for p in "。！？；")
        and (txt.endswith("图") or txt.endswith(("图：", "图:")))
    )


def compute_inline_figure_size(blk, content_w: float, body_h: float) -> tuple[float, float]:
    """Return `(draw_w, draw_h)` in mm for an inline chart/figure block."""
    src_aspect = 0.65
    if getattr(blk, "image_width_mm", None) and getattr(blk, "image_height_mm", None):
        src_aspect = max(0.15, float(blk.image_height_mm) / max(1.0, float(blk.image_width_mm)))
    elif blk.bbox_mm and (blk.bbox_mm[2] - blk.bbox_mm[0]) > 5.0:
        src_aspect = max(0.15, (blk.bbox_mm[3] - blk.bbox_mm[1]) / (blk.bbox_mm[2] - blk.bbox_mm[0]))

    if getattr(blk, "image_width_mm", None):
        draw_w = max(18.0, min(content_w, float(blk.image_width_mm)))
    else:
        draw_w = min(content_w, content_w * 0.88)
    if getattr(blk, "image_height_mm", None):
        draw_h = max(14.0, min(max(20.0, body_h), float(blk.image_height_mm)))
    else:
        draw_h = max(36.0, min(92.0, draw_w * src_aspect))
    return draw_w, draw_h


@dataclass
class ReflowPageBuf:
    """Mutable per-page stroke and overlay accumulator during reflow."""

    page_index: int
    strokes: list[EmittedStroke] = field(default_factory=list)
    placed_blocks: list[PlacedBlockBox] = field(default_factory=list)
    fallback_counts: dict[str, int] = field(default_factory=dict)
    missing_glyphs: list[MissingGlyphBox] = field(default_factory=list)
    applied_rule_label: str = ""
    background_id: str | None = None
    background_opacity: float = 0.72
    writer_id: str | None = None


def collect_remaining_atoms(remaining_lines: list[ShapedLine]) -> list[ShapedAtom]:
    """Flatten remaining lines back into atoms, preserving line breaks for mid-block reflow."""
    atoms: list[ShapedAtom] = []
    for idx, ln in enumerate(remaining_lines):
        if idx > 0 and atoms:
            if remaining_lines[idx - 1].is_last_line:
                atoms.append(ShapedAtom(kind="break"))
            elif not (atoms[-1].is_cjk and ln.atoms and ln.atoms[0].is_cjk):
                atoms.append(ShapedAtom(kind="space", text=" "))
        atoms.extend(ln.atoms)
    return atoms


def resolve_table_geometry(
    table: TableData,
    tcfg: TableConfig,
    x0: float,
    content_w: float,
) -> tuple[float, float]:
    """Compute horizontal offset `tx0` and effective width `eff_w` honoring per-table or global style."""
    eff_style = table.border_style if table.border_style is not None else tcfg.border_style
    ratio = table.width_ratio if table.width_ratio is not None else tcfg.width_ratio
    if eff_style == "compact" and table.width_ratio is None and abs(float(tcfg.width_ratio) - 1.0) < 1e-4:
        ratio = 0.80
    eff_w = max(36.0, min(content_w, content_w * max(0.4, min(1.0, float(ratio)))))
    align = table.align or tcfg.align or "center"
    if align == "left":
        tx0 = x0
    elif align == "right":
        tx0 = x0 + max(0.0, content_w - eff_w)
    else:
        tx0 = x0 + max(0.0, 0.5 * (content_w - eff_w))
    return tx0, eff_w


def resolve_wrap_band_for_obstacles(
    obs_list: list,
    line_x0: float,
    band_w: float,
    y0: float,
    y1: float,
) -> tuple[float, float, float | None]:
    """Return `(eff_x0, eff_w, blocked_jump_y)` after checking floating image obstacles."""
    if not obs_list:
        return line_x0, band_w, None
    eff_x0 = line_x0
    eff_x1 = line_x0 + band_w
    max_jump_y: float | None = None
    for ob in obs_list:
        fx0, fy0, fx1, fy1 = [float(v) for v in ob.float_box_mm]
        if y1 <= fy0 - 1.2 or y0 >= fy1 + 1.2:
            continue
        # Within what the obstacles before have left, which must not become free again
        pad_x0 = max(eff_x0, fx0 - 2.5)
        pad_x1 = min(eff_x1, fx1 + 2.5)
        if pad_x1 <= pad_x0:
            continue
        left_span = pad_x0 - eff_x0
        right_span = eff_x1 - pad_x1
        if left_span >= right_span and left_span >= 18.0:
            eff_x1 = pad_x0
        elif right_span > left_span and right_span >= 18.0:
            eff_x0 = pad_x1
        else:
            max_jump_y = max(max_jump_y or 0.0, fy1 + 1.5)
    if max_jump_y is not None:
        return line_x0, band_w, max_jump_y
    return eff_x0, max(16.0, eff_x1 - eff_x0), None


def skip_float_vertical_for_obstacles(obs_list: list, y0: float, req_h: float) -> float:
    """Advance block top `y0` past any floating image overlapping `[y0, y0 + req_h]`."""
    if not obs_list:
        return y0
    cur_y = y0
    for _ in range(len(obs_list) + 1):
        bumped = False
        for ob in obs_list:
            _, fy0, _, fy1 = [float(v) for v in ob.float_box_mm]
            if not (cur_y + req_h <= fy0 - 1.5 or cur_y >= fy1 + 1.5):
                if fy1 + 2.0 > cur_y:
                    cur_y = fy1 + 2.0
                    bumped = True
        if not bumped:
            break
    return cur_y


def compute_line_need_height(
    ln: ShapedLine,
    blk_font: float,
    blk_pitch: float,
    f_gap: float,
) -> tuple[bool, float]:
    """Return `(has_inline_math, need_h_mm)` for one shaped text line.

    A line with pinyin counts as one without formulas: it may not be tightened around them.
    """
    if ln.pinyin_style is not None:
        marks = 0.2 * blk_font if any(a.underline or a.dots for a in ln.atoms) else 0.0
        return False, max(blk_pitch, ln.pinyin_style.line_mm + marks, ln.ascent_mm + ln.descent_mm)
    has_inline_math = any(a.kind == "math" for a in ln.atoms)
    if not has_inline_math:
        return False, blk_pitch
    math_h = max(blk_font * 0.80, ln.ascent_mm + ln.descent_mm + f_gap)
    if f_gap < 0:
        return True, max(blk_pitch + min(0.0, f_gap * 0.5), math_h)
    return True, max(blk_pitch, math_h)


def compute_ruled_line_slot(
    cursor_y: float,
    y_top: float,
    need_h: float,
    ruled_pitch: float,
    *,
    has_inline_math: bool,
    f_gap: float,
) -> tuple[float, float]:
    """Return `(slot_top, step_h)` snapped to the ruled baseline grid."""
    eff_need = need_h if not (has_inline_math and f_gap <= 0) else min(need_h, ruled_pitch)
    slots = max(1, int(math.ceil((eff_need - 1e-4) / ruled_pitch)))
    step_h = slots * ruled_pitch
    rel = cursor_y - y_top
    slot_idx = int(math.ceil((rel - 0.1) / ruled_pitch))
    slot_top = y_top + slot_idx * ruled_pitch
    return slot_top, step_h


def ruled_formula_slot(
    height_mm: float, ruled_pitch: float, f_gap: float, clear_mm: float, free_below_mm: float
) -> tuple[float, float]:
    """Return `(band_mm, offset_mm)`: the whole rules a display formula takes up and its top within them.

    Text stands low between its rules, which leaves `free_below_mm` above the next line. The formula is
    centered in the space up to that line. Without such space it keeps `clear_mm` within its own band.
    """
    if free_below_mm < 2.0 * clear_mm:
        free_below_mm = 0.0
    margins = max(0.0, f_gap) + (0.0 if free_below_mm else 2.0 * clear_mm)
    band = ruled_pitch * max(1, math.ceil((height_mm + margins - 1e-4) / ruled_pitch))
    return band, 0.5 * (band - height_mm + free_below_mm)


def estimate_text_lines_end_y(
    lines_list: list[ShapedLine],
    blk_font: float,
    blk_pitch: float,
    start_y: float,
    y_top: float,
    after_gap: float,
    *,
    f_gap: float,
    ruled_active: bool,
    ruled_pitch: float,
    include_after_gap: bool,
) -> float:
    """Simulate Y progression across shaped text lines without mutating page state."""
    sim_y = start_y
    for ln in lines_list:
        has_inline_math, need_h = compute_line_need_height(ln, blk_font, blk_pitch, f_gap)
        if ruled_active and ruled_pitch > 0:
            slot_top, step_h = compute_ruled_line_slot(
                sim_y, y_top, need_h, ruled_pitch, has_inline_math=has_inline_math, f_gap=f_gap
            )
            sim_y = slot_top + step_h
        else:
            sim_y = sim_y + need_h
    if include_after_gap:
        if ruled_active and ruled_pitch > 0:
            slots_gap = max(0, round(after_gap / ruled_pitch))
            sim_y += slots_gap * ruled_pitch
        else:
            sim_y = max(y_top, sim_y + after_gap)
    return sim_y
