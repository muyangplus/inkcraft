"""Dual-mode single-line document composer facade: Smart Reflow and Exact Overlay."""

from __future__ import annotations

from inkcraft.api.schemas import ComposedPage, LayoutConfig
from inkcraft.docparse.docir import DocIR
from inkcraft.layout.compose.finalize import (
    apply_global_overlay_transform as _apply_global_overlay_transform,
    finalize_page as _finalize_page,
)
from inkcraft.layout.compose.overlay import compose_overlay as _compose_overlay
from inkcraft.layout.compose.reflow import compose_reflow as _compose_reflow
from inkcraft.layout.compose.regions import RegionFit, compose_field_region as _compose_field_region
from inkcraft.layout.compose.rules import (
    ComposeProgressCB,
    DrawingResolver,
    WriterResolver,
    diff_counts as _diff_counts,
    make_selector_pool as _make_selector_pool,
    matches_page_scope,
    max_explicit_region_page as _max_explicit_region_page,
    resolve_page_rule,
    resolve_page_size as _resolve_page_size,
)
from inkcraft.layout.compose.vertical import compose_vertical as _compose_vertical
from inkcraft.layout.pen_assign import assign_pens
from hwfont_sdk.reader import HwFontReader


def compose_document(
    doc: DocIR,
    reader: HwFontReader | None,
    config: LayoutConfig,
    progress_cb: ComposeProgressCB | None = None,
    writer_resolver: WriterResolver | None = None,
    fits_out: list[RegionFit] | None = None,
    drawing_resolver: DrawingResolver | None = None,
) -> list[ComposedPage]:
    """Deterministic pure-function composition pipeline: `DocIR + HwFontReader + LayoutConfig -> pages`."""
    if progress_cb is not None:
        progress_cb("compose", 0.02, f"开始排版 ({config.mode} 模式)")

    get_selector = _make_selector_pool(reader, config, writer_resolver)

    if config.mode == "overlay":
        pages = _compose_overlay(doc, get_selector, config, progress_cb, fits_out, drawing_resolver)
    elif config.text.writing_direction == "vertical":
        pages = _compose_vertical(doc, get_selector, config, progress_cb, fits_out, drawing_resolver)
    else:
        pages = _compose_reflow(doc, get_selector, config, progress_cb, fits_out, drawing_resolver)
    assign_pens(pages, doc, config)

    if progress_cb is not None:
        progress_cb("done", 1.0, f"排版完成，共 {len(pages)} 页")

    return pages


__all__ = [
    "ComposeProgressCB",
    "DrawingResolver",
    "WriterResolver",
    "compose_document",
    "matches_page_scope",
    "resolve_page_rule",
    "_apply_global_overlay_transform",
    "_compose_field_region",
    "_compose_overlay",
    "_compose_reflow",
    "_diff_counts",
    "_finalize_page",
    "_make_selector_pool",
    "_max_explicit_region_page",
    "_resolve_page_size",
]
