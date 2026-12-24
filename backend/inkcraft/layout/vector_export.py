"""Printable vector exports of composed pages: multi-page PDF and single-page SVG.

Only what ends up on the paper is exported: the strokes and, on request, the underlay below them.
"""

from __future__ import annotations

import base64
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
import io
from itertools import groupby
from pathlib import Path
import re
from xml.sax.saxutils import escape

import numpy as np
from PIL import Image

from inkcraft.api.schemas import ComposedPage, PageConfig, StrokeItem

PT_PER_MM = 72.0 / 25.4
LINE_WIDTH_MM = 0.4

_XML_FORBIDDEN_RE = re.compile("[^\t\n\r\u0020-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")


@dataclass(frozen=True, slots=True)
class Underlay:
    """Image drawn below the strokes; one that cannot be read is left out, as on the canvas."""

    path: Path
    rect_mm: tuple[float, float, float, float]  # x, y, width, height
    opacity: float


def background_rect_mm(
    cfg: PageConfig,
    page_w: float,
    page_h: float,
    image_size_mm: tuple[float, float] | None,
) -> tuple[float, float, float, float]:
    """Where the canvas places a background sheet (see ``VectorCanvasStage.tsx``)."""
    ox, oy = cfg.underlay_offset_x_mm, cfg.underlay_offset_y_mm
    if cfg.underlay_fit == "custom":
        return ox, oy, cfg.underlay_width_mm or page_w, cfg.underlay_height_mm or page_h
    if cfg.underlay_fit == "contain" and image_size_mm is not None:
        w, h = image_size_mm
        scale = min(page_w / w, page_h / h)
        w, h = w * scale, h * scale
        return (page_w - w) / 2 + ox, (page_h - h) / 2 + oy, w, h
    return ox, oy, page_w, page_h


def _colour_runs(
    page: ComposedPage, ink: str, pen_colors: Sequence[str]
) -> Iterator[tuple[str, Iterator[list[list[float]]]]]:
    """Points of the strokes in writing order, grouped into runs of one colour.

    Like on the canvas (see ``penPaint.ts``), a stroke has the colour of its pen, or ``ink`` when
    there is no such pen. As in the Float32 export, single points are skipped.
    """

    def colour(stroke: StrokeItem) -> str:
        return pen_colors[stroke.pen] if 0 <= stroke.pen < len(pen_colors) else ink

    drawable = (s for s in page.strokes if len(s.pts) >= 4)
    for key, strokes in groupby(drawable, colour):
        yield key, (
            np.asarray(s.pts[: len(s.pts) // 2 * 2], dtype=np.float64).round(2).reshape(-1, 2).tolist()
            for s in strokes
        )


def _blended_png(underlay: Underlay) -> bytes | None:
    """The image as it looks on white paper at the given opacity, so the PDF needs no transparency."""
    try:
        with Image.open(underlay.path) as src:
            image = src.convert("RGBA")
    except OSError:
        return None
    white = Image.new("RGBA", image.size, "white")
    flat = Image.alpha_composite(white, image)
    out = io.BytesIO()
    Image.blend(white, flat, underlay.opacity).convert("RGB").save(out, format="PNG")
    return out.getvalue()


def _readable_png(path: Path) -> bytes | None:
    try:
        data = path.read_bytes()
        with Image.open(io.BytesIO(data)) as image:
            return data if image.format == "PNG" else None
    except OSError:
        return None


def _pdf_strokes(page: ComposedPage, ink: str, pen_colors: Sequence[str]) -> bytes:
    parts = [
        # Millimetres from the top left corner, y pointing down
        f"q {PT_PER_MM:.6f} 0 0 {-PT_PER_MM:.6f} 0 {page.height_mm * PT_PER_MM:.4f} cm",
        f"1 J 1 j {LINE_WIDTH_MM} w",
    ]
    for colour, polylines in _colour_runs(page, ink, pen_colors):
        r, g, b = (int(colour[i : i + 2], 16) / 255 for i in (1, 3, 5))
        parts.append(f"{r:.4f} {g:.4f} {b:.4f} RG")
        for (x0, y0), *rest in polylines:
            parts.append(f"{x0} {y0} m " + " ".join([f"{x} {y} l" for x, y in rest]) + " S")
    parts.append("Q")
    return "\n".join(parts).encode("ascii")


def export_pdf(
    pages: Iterable[tuple[ComposedPage, Underlay | None]],
    *,
    ink: str,
    title: str,
    pen_colors: Sequence[str] = (),
) -> bytes:
    """Render pages at their physical size. ``ink`` is ``#RRGGBB``, as are the colours of the pens."""
    import pymupdf as fitz

    images: dict[tuple[Path, float], int | None] = {}  # xref of every embedded underlay
    with fitz.open() as pdf:
        for page, underlay in pages:
            sheet = pdf.new_page(width=page.width_mm * PT_PER_MM, height=page.height_mm * PT_PER_MM)
            xref = pdf.get_new_xref()
            pdf.update_object(xref, "<<>>")
            pdf.update_stream(xref, _pdf_strokes(page, ink, pen_colors), compress=True)
            # Replaces the contents of the page, so the underlay has to follow
            sheet.set_contents(xref)
            if underlay is None:
                continue
            x, y, w, h = (v * PT_PER_MM for v in underlay.rect_mm)
            place = {"rect": fitz.Rect(x, y, x + w, y + h), "overlay": False, "keep_proportion": False}
            key = (underlay.path, underlay.opacity)
            if key not in images:
                png = _blended_png(underlay)
                images[key] = sheet.insert_image(stream=png, **place) if png else None
            elif images[key]:
                sheet.insert_image(xref=images[key], **place)
        pdf.set_metadata({"title": title, "creator": "InkCraft"})
        return pdf.tobytes(deflate=True)


def export_svg(
    page: ComposedPage,
    underlay: Underlay | None,
    *,
    ink: str,
    title: str,
    pen_colors: Sequence[str] = (),
) -> bytes:
    """Render one page with millimetres as user units; colours are given as for ``export_pdf``."""
    w, h = f"{page.width_mm:.6g}", f"{page.height_mm:.6g}"
    parts = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}mm" height="{h}mm" viewBox="0 0 {w} {h}">',
        f"<title>{escape(_XML_FORBIDDEN_RE.sub('', title))}</title>",
        f'<rect width="{w}" height="{h}" fill="#FFFFFF"/>',
    ]
    if underlay is not None and (png := _readable_png(underlay.path)):
        x, y, uw, uh = (f"{v:.6g}" for v in underlay.rect_mm)
        parts.append(
            f'<image x="{x}" y="{y}" width="{uw}" height="{uh}" opacity="{underlay.opacity:.4g}"'
            f' preserveAspectRatio="none" href="data:image/png;base64,{base64.b64encode(png).decode()}"/>'
        )
    for colour, polylines in _colour_runs(page, ink, pen_colors):
        parts.append(
            f'<g fill="none" stroke="{colour}" stroke-width="{LINE_WIDTH_MM}"'
            ' stroke-linecap="round" stroke-linejoin="round">'
        )
        parts += [f'<path d="M{" ".join([f"{x} {y}" for x, y in points])}"/>' for points in polylines]
        parts.append("</g>")
    parts.append("</svg>\n")
    return "\n".join(parts).encode("utf-8")
