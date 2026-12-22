"""Rasterize a composed page so that an assistant can look at it."""

from __future__ import annotations

import io
from typing import Any

from PIL import Image, ImageDraw

_LONG_EDGE_PX = 1400
_SUPERSAMPLE = 2
_PEN_MM = 0.4
_PAPER = 255
_INK = 25
_MISSING = 170


def render_page_png(paths: dict[str, Any], missing_boxes_mm: list[list[float]]) -> bytes:
    """Draw page strokes (page mm, top-left origin) as grayscale PNG; missing characters are gray boxes."""
    width, height = float(paths["width_mm"]), float(paths["height_mm"])
    out_scale = _LONG_EDGE_PX / max(width, height)
    scale = out_scale * _SUPERSAMPLE
    image = Image.new("L", (round(width * scale), round(height * scale)), _PAPER)
    draw = ImageDraw.Draw(image)
    for box in missing_boxes_mm:
        draw.rectangle([v * scale for v in box], outline=_MISSING, width=2 * _SUPERSAMPLE)
    pen_px = max(1, round(_PEN_MM * scale))
    for stroke in paths["strokes"]:
        draw.line([v * scale for v in stroke["pts"]], fill=_INK, width=pen_px, joint="curve")
    image = image.resize((round(width * out_scale), round(height * out_scale)), Image.Resampling.LANCZOS)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()
