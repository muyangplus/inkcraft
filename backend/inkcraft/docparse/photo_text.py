"""Printed or handwritten text of a photo as paragraphs, recognized offline with PP-OCR.

Uses the models bundled in ``rapidocr-onnxruntime`` (the ``ocr`` extra), so no photo leaves the
computer. Horizontal text in one column only.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import importlib.util
import io
import logging
import math
import re
from statistics import median
from typing import Any

import numpy as np
from PIL import Image, ImageOps, UnidentifiedImageError

logger = logging.getLogger(__name__)

MAX_PIXELS = 100_000_000
_MAX_SIDE = 4000  # the engine scales down further, but a smaller array saves memory

_CJK = r"\u2e80-\u9fff\uf900-\ufaff\uff00-\uffef\u3000-\u303f“”‘’…—"
_CJK_END_RE = re.compile(f"[{_CJK}]$")
_CJK_START_RE = re.compile(f"^[{_CJK}]")
# Western text breaks between words, so its lines end short of the margin in mid-sentence
_RAGGED_RE = re.compile(r"[a-z,-]\n[a-z]")
# "1." must not be the start of "1.5 米"
_ITEM_RE = re.compile(
    r"^(?:[-•·●○]\s*|\d{1,2}(?:[.．](?!\d)|[、)）])|[(（](?:\d{1,2}|[一二三四五六七八九十]+)[)）]|[一二三四五六七八九十]+[、.．])"
)


class PhotoTextUnavailable(RuntimeError):
    """The optional recognition component is missing or does not start."""


class InvalidPhoto(ValueError):
    """Not an image that can be read; the message is for the user."""


@dataclass
class TextLine:
    text: str
    score: float
    box: tuple[float, float, float, float]  # upright, in pixels
    # Position after levelling the photo, which rows and paragraphs are found from
    left: float
    right: float
    middle: float
    height: float


@dataclass
class PhotoText:
    width: int
    height: int
    lines: list[TextLine]  # in reading order
    text: str
    sideways: bool


def is_photo_text_available() -> bool:
    return all(importlib.util.find_spec(name) is not None for name in ("onnxruntime", "rapidocr_onnxruntime"))


@lru_cache(maxsize=1)
def _load_engine() -> Any:
    try:
        from rapidocr_onnxruntime import RapidOCR  # type: ignore[import-not-found]

        # By default lines it is unsure of are left out without a trace
        return RapidOCR(text_score=0.0)
    except Exception as exc:
        logger.warning("文字识别组件加载失败: %s", exc)
        raise PhotoTextUnavailable(str(exc)) from exc


def _open_photo(data: bytes) -> Image.Image:
    try:
        with Image.open(io.BytesIO(data)) as image:
            if image.width * image.height > MAX_PIXELS:
                raise InvalidPhoto("照片尺寸过大，请缩小到 1 亿像素以内再导入")
            image.draft("RGB", (_MAX_SIDE, _MAX_SIDE))
            upright = ImageOps.exif_transpose(image)
            if upright.mode in ("RGBA", "LA", "PA") or "transparency" in upright.info:
                rgba = upright.convert("RGBA")
                upright = Image.new("RGB", rgba.size, "white")
                upright.paste(rgba, mask=rgba.getchannel("A"))
            upright = upright.convert("RGB")
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, SyntaxError) as exc:
        raise InvalidPhoto("无法读取这张照片，请转换为 JPG 或 PNG 后再导入") from exc
    upright.thumbnail((_MAX_SIDE, _MAX_SIDE))
    return upright


def recognize_photo(data: bytes) -> PhotoText:
    """Recognize the text of one photo. Raises InvalidPhoto or PhotoTextUnavailable."""
    image = _open_photo(data)
    engine = _load_engine()
    found, _ = engine(np.asarray(image)[:, :, ::-1].copy())
    quads = [(np.asarray(q, dtype=float), str(text).strip(), float(score)) for q, text, score in found or []]
    quads = [item for item in quads if item[1]]
    lines = _measure(quads)
    rows = _group_rows(lines)
    return PhotoText(
        width=image.width,
        height=image.height,
        lines=[line for row in rows for line in row],
        text=join_paragraphs(rows),
        sideways=_is_sideways(quads),
    )


def _is_sideways(quads: list[tuple[np.ndarray, str, float]]) -> bool:
    tall = 0
    for quad, _, _ in quads:
        width, height = np.ptp(quad[:, 0]), np.ptp(quad[:, 1])
        tall += int(height > 1.5 * width)
    return len(quads) >= 3 and tall > 0.6 * len(quads)


def _measure(quads: list[tuple[np.ndarray, str, float]]) -> list[TextLine]:
    """Positions with the tilt of the photo taken out."""
    tilts = []
    for quad, _, _ in quads:
        dx, dy = quad[1] - quad[0]
        if dx > 3 * np.linalg.norm(quad[3] - quad[0]):  # short boxes say little about the direction
            tilts.append(math.atan2(dy, dx))
    tilt = median(tilts) if tilts else 0.0
    cos, sin = math.cos(-tilt), math.sin(-tilt)
    lines = []
    for quad, text, score in quads:
        x = quad[:, 0] * cos - quad[:, 1] * sin
        y = quad[:, 0] * sin + quad[:, 1] * cos
        lines.append(
            TextLine(
                text=text,
                score=score,
                box=(quad[:, 0].min(), quad[:, 1].min(), quad[:, 0].max(), quad[:, 1].max()),
                left=float(x.min()),
                right=float(x.max()),
                middle=float(y.mean()),
                height=max(1.0, float(np.linalg.norm(quad[3] - quad[0]))),
            )
        )
    return lines


def _group_rows(lines: list[TextLine]) -> list[list[TextLine]]:
    """Boxes side by side form one row of text."""
    rows: list[list[TextLine]] = []
    for line in sorted(lines, key=lambda item: item.middle):
        if rows:
            last = rows[-1]
            middle = sum(item.middle for item in last) / len(last)
            beside = all(line.left >= item.right - line.height or line.right <= item.left + line.height for item in last)
            if beside and abs(line.middle - middle) < 0.5 * min(line.height, last[0].height):
                last.append(line)
                continue
        rows.append([line])
    for row in rows:
        row.sort(key=lambda item: item.left)
    return rows


def _glue(left: str, right: str) -> str:
    """The end of one line and the start of the next as running text."""
    if not left or not right:
        return left + right
    if _CJK_END_RE.search(left) or _CJK_START_RE.search(right):
        return left + right
    if left.endswith("-") and left[-2:-1].isalpha() and right[0].islower():
        return left[:-1] + right
    return f"{left} {right}"


def join_paragraphs(rows: list[list[TextLine]]) -> str:
    """Rows as paragraphs: the line breaks of the paper are not those of the manuscript."""
    if not rows:
        return ""
    texts, lefts, rights, middles, heights = [], [], [], [], []
    for row in rows:
        text = row[0].text
        for before, item in zip(row, row[1:]):
            gap = item.left - before.right
            text = f"{text} {item.text}" if gap > 0.8 * item.height else _glue(text, item.text)
        texts.append(text)
        lefts.append(row[0].left)
        rights.append(row[-1].right)
        middles.append(sum(item.middle for item in row) / len(row))
        heights.append(median(item.height for item in row))

    size = median(heights)
    pitches = [b - a for a, b in zip(middles, middles[1:])]
    pitch = median(pitches) if pitches else 0.0
    # Most lines start at the margin, whereas in a narrow list none may reach the right one
    margin_left = float(np.quantile(lefts, 0.25))
    margin_right = float(np.quantile(rights, 0.9))

    paragraphs = [texts[0]]
    for i in range(1, len(rows)):
        starts_new = (
            middles[i] - middles[i - 1] > 1.5 * pitch
            or lefts[i] > margin_left + 1.2 * size
            or (rights[i - 1] < margin_right - 2.5 * size and not _RAGGED_RE.search(f"{texts[i - 1]}\n{texts[i]}"))
            or not 0.7 < heights[i] / heights[i - 1] < 1.43
            or _ITEM_RE.match(texts[i])
        )
        if starts_new:
            paragraphs.append(texts[i])
        else:
            paragraphs[-1] = _glue(paragraphs[-1], texts[i])
    return "\n\n".join(paragraphs)
