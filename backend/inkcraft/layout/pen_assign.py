"""Decide which pen draws each stroke of a composed layout (multi-colour writing)."""

from __future__ import annotations

import math

from inkcraft.api.schemas import ComposedPage, InkConfig, LayoutConfig, StrokeItem, WritingRegion
from inkcraft.docparse.docir import DocIR
from inkcraft.layout.compose.rules import matches_page_scope

_REGION_PREFIX = "region:"
# Hand jitter may push a stroke slightly over the edge of the region it belongs to.
_REGION_SLACK_MM = 5.0


def assign_pens(pages: list[ComposedPage], doc: DocIR, config: LayoutConfig) -> None:
    """Set ``StrokeItem.pen`` in place. Without multi-colour writing every stroke keeps pen 0."""
    ink = config.ink
    if not ink.enabled:
        return
    index_of = {p.pen_id: i for i, p in enumerate(ink.pens)}
    block_types = {b.block_id: b.type for b in doc.blocks}
    region_pens = {r.region_id: index_of.get(r.pen_id, 0) for r in config.regions if r.pen_id}

    for page in pages:
        # Body text flows through body regions but keeps the ids of its document blocks.
        bodies = (
            [
                r
                for r in config.regions
                if r.enabled and r.role == "body" and matches_page_scope(r.page_scope, page.page_index)
            ]
            if config.mode == "reflow"
            else []
        )
        if not any(r.pen_id for r in bodies):
            bodies = []
        for stroke in page.strokes:
            region_id = None
            if stroke.block_id.startswith(_REGION_PREFIX):
                region_id = stroke.block_id[len(_REGION_PREFIX) :]
            elif bodies and stroke.kind != "rule":
                region_id = _body_region_of(stroke, bodies)
            if region_id in region_pens:
                stroke.pen = region_pens[region_id]
            else:
                stroke.pen = index_of.get(_rule_pen_id(ink, stroke, block_types.get(stroke.block_id)), 0)


def _rule_pen_id(ink: InkConfig, stroke: StrokeItem, block_type: str | None) -> str:
    if stroke.kind == "rule":
        return ink.ruled_pen
    if block_type == "heading":
        return ink.heading_pen
    if block_type == "caption":
        return ink.caption_pen
    if stroke.kind == "formula":
        return ink.formula_pen
    if stroke.kind == "chart":
        return ink.chart_pen
    # Only border lines may be drawn backwards; the text in table cells may not.
    if stroke.kind == "table" and stroke.reversible:
        return ink.table_line_pen
    return ink.text_pen


def _body_region_of(stroke: StrokeItem, bodies: list[WritingRegion]) -> str | None:
    """The body region nearest to the middle of ``stroke``, unless it lies outside all of them."""
    xs, ys = stroke.pts[0::2], stroke.pts[1::2]
    cx, cy = 0.5 * (min(xs) + max(xs)), 0.5 * (min(ys) + max(ys))

    def distance(r: WritingRegion) -> float:
        dx = max(r.x_mm - cx, 0.0, cx - (r.x_mm + r.width_mm))
        dy = max(r.y_mm - cy, 0.0, cy - (r.y_mm + r.height_mm))
        return math.hypot(dx, dy)

    nearest = min(bodies, key=distance)
    return nearest.region_id if distance(nearest) <= _REGION_SLACK_MM else None
