"""Writing-area-driven automatic typography solver (`lines_per_page`, `chars_per_line`, `auto_font_size`)."""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from inkcraft.writers.selector import VariantSelector


def compute_effective_line_pitch_mm(
    font_mm: float,
    line_spacing: float,
    line_spacing_mm: float | None,
    char_sy: float,
    ruled_pitch_mm: float = 0.0,
) -> float:
    """Compute effective line-to-line vertical pitch supporting arbitrary decimals and negatives.

    Positive values act directly as multiplier (`>0`) or fixed mm (`>0`).
    Non-positive values act as tightening offsets (`font*char_sy + offset_mm` or `font*(1+ratio)*char_sy`).
    Clamped at `0.8 mm` to prevent backwards motion or infinite page-break loops.
    """
    eff_sy = max(0.3, float(char_sy))
    if line_spacing_mm is not None:
        val = float(line_spacing_mm)
        raw = val if val > 0.0 else (float(font_mm) * eff_sy + val)
    else:
        ratio = float(line_spacing)
        raw = (float(font_mm) * ratio * eff_sy) if ratio > 0.0 else (float(font_mm) * (1.0 + ratio) * eff_sy)
    eff = max(0.8, raw)
    if ruled_pitch_mm > 0.0:
        eff = max(eff, float(ruled_pitch_mm))
    return eff


def estimate_cjk_advance_ratio(selector: VariantSelector | None, units_per_em: float = 1000.0) -> float:
    """Return typical CJK advance ratio (`advance_u / units_per_em`) without mutating selector state."""
    upm = max(1.0, float(units_per_em))
    reader = getattr(selector, "reader", None)
    if reader is None:
        members = getattr(selector, "members", None)
        if members:
            reader = getattr(members[0][0], "reader", None)
    if reader is None:
        return 1.0
    samples: list[float] = []
    for ch in "的一是在不中大":
        try:
            vs = reader.variants(ch)
        except Exception:
            vs = []
        if vs:
            samples.append(float(vs[0].advance) / upm)
    if samples:
        avg = sum(samples) / len(samples)
        return max(0.55, min(1.25, avg))
    default_adv = getattr(getattr(reader, "meta", None), "default_advance", 0)
    if default_adv and default_adv > 0:
        return max(0.55, min(1.25, float(default_adv) / upm))
    return 1.0


@dataclass(frozen=True, slots=True)
class ResolvedAreaTypography:
    """Typography parameters resolved from a writing area box `(area_w_mm, area_h_mm)`."""

    font_size_mm: float
    line_pitch_mm: float
    line_spacing_mm: float | None
    char_spacing: float
    ruled_pitch_mm: float
    grid_col_pitch_mm: float | None
    estimated_lines: int
    estimated_chars_per_line: int
    auto_line_pitch: bool
    auto_font_size: bool
    auto_char_spacing: bool


def resolve_writing_area_typography(
    *,
    area_w_mm: float,
    area_h_mm: float,
    font_size_mm: float,
    line_spacing: float,
    line_spacing_mm: float | None,
    char_spacing: float,
    char_scale_x: float = 1.0,
    char_scale_y: float = 1.0,
    ruled_style: str = "none",
    ruled_pitch_mm: float = 9.0,
    lines_per_page: int | None = None,
    chars_per_line: int | None = None,
    auto_font_size: bool = False,
    auto_font_ratio: float = 0.68,
    cjk_advance_ratio: float = 1.0,
    lpp_reference_h_mm: float | None = None,
) -> ResolvedAreaTypography:
    """Resolve effective font size, line pitch, char spacing, and ruled pitch from a writing area."""
    w = max(4.0, float(area_w_mm))
    h = max(3.0, float(area_h_mm))
    ref_h = max(3.0, float(lpp_reference_h_mm)) if lpp_reference_h_mm is not None else h
    sx = max(0.3, float(char_scale_x))
    sy = max(0.3, float(char_scale_y))
    adv = max(0.55, min(1.25, float(cjk_advance_ratio)))
    ratio = max(0.35, min(0.98, float(auto_font_ratio)))

    lpp = int(lines_per_page) if lines_per_page is not None and int(lines_per_page) >= 1 else None
    cpl = int(chars_per_line) if chars_per_line is not None and int(chars_per_line) >= 1 else None

    target_pitch = max(1.2, ref_h / lpp) if lpp is not None else None
    safe_w = max(2.0, w - 0.15) if w > 6.0 else w
    target_cell_w = max(1.2, safe_w / cpl) if cpl is not None else None

    eff_font = max(1.5, min(40.0, float(font_size_mm)))
    used_auto_font = False
    if auto_font_size and (target_pitch is not None or target_cell_w is not None):
        candidates: list[float] = []
        if target_pitch is not None:
            candidates.append((target_pitch * ratio) / sy)
        if target_cell_w is not None:
            if target_pitch is not None:
                candidates.append((target_cell_w * 0.92) / (sx * adv))
            else:
                candidates.append(target_cell_w / (sx * adv * max(0.7, 1.0 + float(char_spacing))))
        if candidates:
            eff_font = max(1.5, min(40.0, min(candidates)))
            used_auto_font = True

    eff_char_spacing = float(char_spacing)
    used_auto_cspace = False
    if target_cell_w is not None:
        denom = max(0.3, eff_font * sx * adv)
        eff_char_spacing = max(-0.3, min(1.5, target_cell_w / denom - 1.0))
        used_auto_cspace = True

    ruled_active = ruled_style in {"lines", "grid"}
    if ruled_active and target_pitch is not None:
        eff_ruled_pitch = max(2.0, target_pitch)
    else:
        eff_ruled_pitch = max(2.0, float(ruled_pitch_mm))

    if ruled_style == "grid":
        grid_col_pitch: float | None = max(2.0, target_cell_w) if target_cell_w is not None else eff_ruled_pitch
    else:
        grid_col_pitch = None

    if target_pitch is not None:
        eff_lspace_mm: float | None = target_pitch
        eff_pitch = max(0.8, target_pitch)
    else:
        eff_lspace_mm = float(line_spacing_mm) if line_spacing_mm is not None else None
        eff_pitch = compute_effective_line_pitch_mm(
            eff_font,
            line_spacing,
            eff_lspace_mm,
            sy,
            ruled_pitch_mm=(eff_ruled_pitch if ruled_active else 0.0),
        )

    est_lines = max(1, int(math.floor((h + 0.05) / max(0.8, eff_pitch))))
    char_adv_mm = (
        grid_col_pitch
        if grid_col_pitch is not None
        else max(0.2 * eff_font, eff_font * sx * adv * (1.0 + eff_char_spacing))
    )
    est_chars = max(1, int(math.floor((w + 0.05) / max(0.8, char_adv_mm))))

    return ResolvedAreaTypography(
        font_size_mm=round(eff_font, 4),
        line_pitch_mm=round(eff_pitch, 4),
        line_spacing_mm=round(eff_lspace_mm, 4) if eff_lspace_mm is not None else None,
        char_spacing=round(eff_char_spacing, 4),
        ruled_pitch_mm=round(eff_ruled_pitch, 4),
        grid_col_pitch_mm=round(grid_col_pitch, 4) if grid_col_pitch is not None else None,
        estimated_lines=est_lines,
        estimated_chars_per_line=est_chars,
        auto_line_pitch=target_pitch is not None,
        auto_font_size=used_auto_font,
        auto_char_spacing=used_auto_cspace,
    )
