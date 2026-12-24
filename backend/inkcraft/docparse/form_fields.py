"""Find the blanks of an empty form: cells, boxes and underlines.

Works on the image of the sheet, so a scan and a PDF are treated alike. Characters are only used to
name the blanks and are available for PDFs that contain text. Nothing is guessed about a sheet that
was photographed at an angle: only a small rotation, as left by a scanner, is compensated.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field, replace
import math
from pathlib import Path
from typing import Literal, NamedTuple

import numpy as np
from PIL import Image
import pymupdf as fitz
from shapely.geometry import LineString
from shapely.ops import polygonize, unary_union

FieldKind = Literal["cell", "grid", "line", "lines"]

MAX_FIELDS = 300

_PX_PER_MM = 6.0  # resolution the image is analysed at, about 150 dpi
_LINE_CONTRAST = 16  # grey levels between a printed line and the paper next to it
_INK_CONTRAST = 40  # the same for characters
_MAX_LINE_MM = 1.3  # thickness
_MIN_RULE_MM = 4.0  # shortest piece of line that may belong to a cell
_MIN_BLANK_LINE_MM = 10.0  # shortest underline to write on
_MIN_PRINTED_LINE_MM = 6.0  # anything shorter outside a table may be a stroke of a character
_SNAP_MM = 0.9  # lines this close to each other are meant to touch
_MIN_CELL_W, _MIN_CELL_H = 4.4, 4.2
_MAX_SKEW_DEG = 3.0
_PAD_MM = 0.7  # between a printed line and the region

# Characters that draw the blank itself or only surround it
_BLANK_CHARS = set("_＿.…·‥—-─━ \t\u3000\xa0")
_LABEL_TRIM = "：:（）()【】[]，,。；;、*＊/|"


class CharBox(NamedTuple):
    """A printed character and its box in fractions of the sheet."""

    text: str
    x0: float
    y0: float
    x1: float
    y1: float


@dataclass(frozen=True)
class FormField:
    kind: FieldKind
    x_mm: float
    y_mm: float
    width_mm: float
    height_mm: float
    name: str = ""  # empty when the sheet has no readable text for it
    rows: int = 1
    columns: int = 1  # boxes for one character each
    pitch_mm: float = 0.0  # from one row to the next


@dataclass(frozen=True)
class FormFields:
    fields: list[FormField] = field(default_factory=list)
    skew_deg: float = 0.0
    truncated: bool = False


class _Rect(NamedTuple):
    x0: float
    y0: float
    x1: float
    y1: float

    @property
    def w(self) -> float:
        return self.x1 - self.x0

    @property
    def h(self) -> float:
        return self.y1 - self.y0


class _Line(NamedTuple):
    """A straight line; ``pos`` is across it, ``a`` to ``b`` along it."""

    pos: float
    a: float
    b: float
    thick: float


@dataclass
class _Cell:
    rect: _Rect
    ink: list[_Rect]  # printed content, one box per row of text
    blank: _Rect | None = None
    label: str = ""


def pdf_page_chars(page: fitz.Page) -> list[CharBox]:
    """Visible characters of a PDF page as it is displayed."""
    w, h = float(page.rect.width), float(page.rect.height)
    if w <= 0 or h <= 0:
        return []
    out: list[CharBox] = []
    for block in page.get_text("rawdict").get("blocks", []):
        for line in block.get("lines", []):
            for span in line.get("spans", []):
                for ch in span.get("chars", []):
                    if ch["c"] in _BLANK_CHARS or not ch["c"].isprintable():
                        continue
                    r = fitz.Rect(ch["bbox"]) * page.rotation_matrix
                    out.append(CharBox(ch["c"], r.x0 / w, r.y0 / h, r.x1 / w, r.y1 / h))
    return out


# -- image -> lines ---------------------------------------------------------------------------


def _slide(a: np.ndarray, size: int, op: np.ufunc) -> np.ndarray:
    """Running maximum or minimum of ``size`` rows, centred."""
    before = size // 2
    padded = np.pad(a, ((before, size - 1 - before), (0, 0)), mode="edge")
    out = padded[: a.shape[0]].copy()
    for shift in range(1, size):
        op(out, padded[shift : shift + a.shape[0]], out=out)
    return out


def _dark_against_sides(gray: np.ndarray, size: int) -> np.ndarray:
    """How much darker each pixel is than the paper above and below (shading does not matter)."""
    size |= 1
    closed = _slide(_slide(gray, size, np.maximum), size, np.minimum)
    return closed - np.minimum(gray, closed)


def _runs(mask: np.ndarray, min_len: int) -> np.ndarray:
    """``(row, start, end)`` of the runs of at least ``min_len`` set pixels."""
    edges = np.zeros((mask.shape[0], mask.shape[1] + 1), dtype=np.int8)
    edges[:, :-1] = mask
    edges[:, 1:] -= mask
    rows, starts = np.nonzero(edges == 1)
    ends = np.nonzero(edges == -1)[1]
    keep = ends - starts >= min_len
    return np.stack([rows[keep], starts[keep], ends[keep]], axis=1)


def _fill_gaps(mask: np.ndarray, gap: int) -> np.ndarray:
    """Close gaps of up to ``gap`` pixels along the rows."""
    out = mask.copy()
    for row, start, end in _runs(~mask, 1):
        if start > 0 and end < mask.shape[1] and end - start <= gap:
            out[row, start:end] = True
    return out


def _merge_runs(runs: np.ndarray) -> list[_Line]:
    """Runs in neighbouring rows that overlap belong to one line."""
    open_lines: list[list[int]] = []  # first row, last row, start, end
    done: list[list[int]] = []
    for row, start, end in runs.tolist():
        still = []
        hit: list[int] | None = None
        for ln in open_lines:
            if ln[1] < row - 2:
                done.append(ln)
                continue
            if start <= ln[3] and end >= ln[2]:
                if hit is None:
                    ln[1], ln[2], ln[3] = row, min(ln[2], start), max(ln[3], end)
                    hit = ln
                else:
                    hit[0], hit[2], hit[3] = min(hit[0], ln[0]), min(hit[2], ln[2]), max(hit[3], ln[3])
                    continue
            still.append(ln)
        if hit is None:
            still.append([row, row, start, end])
        open_lines = still
    return [_Line((a + b + 1) / 2, s, e, b - a + 1) for a, b, s, e in done + open_lines]


def _solid_lines(gray: np.ndarray, px: float) -> list[_Line]:
    """Horizontal lines, in pixels."""
    mask = _dark_against_sides(gray, round(2 * _MAX_LINE_MM * px)) >= _LINE_CONTRAST
    # A line that is not quite level moves to the next row every few millimetres
    thick = mask.copy()
    thick[1:] |= mask[:-1]
    thick = _fill_gaps(thick, max(1, round(0.3 * px)))
    lines = _merge_runs(_runs(thick, round(_MIN_RULE_MM * px)))
    return [
        ln._replace(pos=ln.pos - 0.5, thick=ln.thick - 1)
        for ln in lines
        if ln.thick - 1 <= _MAX_LINE_MM * px + 1
    ]


def _dotted_lines(gray: np.ndarray, px: float, known: Sequence[_Line]) -> list[_Line]:
    """Rows of dots or dashes with nothing right above and below, unlike a row of text."""
    mask = _dark_against_sides(gray, round(2 * _MAX_LINE_MM * px)) >= _LINE_CONTRAST
    for ln in known:
        top, bottom = int(ln.pos - ln.thick / 2 - 2), int(ln.pos + ln.thick / 2 + 3)
        mask[max(0, top) : bottom, int(ln.a) : int(ln.b)] = False
    # Leave out strokes of characters, so that a label right before the dots does not hide them
    reach = round(1.2 * px)
    count = np.cumsum(np.pad(mask, ((reach + 1, reach), (0, 0))), axis=0, dtype=np.int32)
    mask &= count[2 * reach + 1 :] - count[: -2 * reach - 1] <= 0.8 * px
    filled = _fill_gaps(mask, round(2.3 * px))
    out: list[_Line] = []
    for ln in _merge_runs(_runs(filled, round(_MIN_BLANK_LINE_MM * px))):
        if ln.thick > 0.8 * px:
            continue
        a, b = int(ln.a), int(ln.b)
        top, bottom = int(ln.pos - ln.thick / 2), math.ceil(ln.pos + ln.thick / 2)
        marks = mask[top:bottom, a:b].any(axis=0)
        margin, gap = max(2, round(0.9 * px)), 1
        above = mask[max(0, top - gap - margin) : max(0, top - gap), a:b]
        below = mask[bottom + gap : bottom + gap + margin, a:b]
        near = above.any(axis=0).mean() if above.size else 0.0
        near = max(near, below.any(axis=0).mean() if below.size else 0.0)
        # At least four marks, evenly spread; single specks in a row do not count
        count = int(np.count_nonzero(np.diff(marks.astype(np.int8)) == 1)) + int(marks[:1].sum())
        if near <= 0.04 and count >= 4 and marks.mean() >= 0.12:
            out.append(ln)
    return out


def _estimate_skew(gray: np.ndarray, px: float) -> float:
    """Rotation of the printed lines in degrees, from the pieces that are level enough to follow."""
    found: list[tuple[float, float]] = []  # angle, weight
    for image, sign in ((gray, 1.0), (gray.T, -1.0)):
        mask = _dark_against_sides(image, round(2 * _MAX_LINE_MM * px)) >= _LINE_CONTRAST
        step = max(1, round(2.0 * px))
        reach = math.ceil(math.tan(math.radians(_MAX_SKEW_DEG)) * 30 * px)
        height, width = mask.shape
        span = round(30 * px)
        for x0 in range(0, width - span, span // 2):
            # Darkness of rows in narrow strips, sheared until the strips agree best
            strips = [mask[:, x : x + step].mean(axis=1) for x in range(x0, x0 + span, step)]
            stack = np.stack([s >= 0.8 for s in strips]).astype(np.float32)
            if stack.sum() < 6:
                continue
            best = (0.0, 0.0)
            for shear in range(-reach, reach + 1):
                moved = [
                    np.roll(s, -round(shear * i / (len(strips) - 1))) for i, s in enumerate(stack)
                ]
                level = np.sum(moved, axis=0)
                score = float(np.sum(np.where(level >= 0.8 * len(strips), level, 0.0) ** 2))
                # Of equally good shears the smallest is the honest one
                if score > best[1] * 1.001 or (score == best[1] and abs(shear) < abs(best[0])):
                    best = (float(shear), score)
            if best[1] > 0:
                angle = math.degrees(math.atan2(best[0], span * (len(strips) - 1) / len(strips)))
                found.append((sign * angle, best[1]))
    if not found:
        return 0.0
    found.sort()
    total, seen = sum(w for _, w in found), 0.0
    for angle, weight in found:
        seen += weight
        if seen >= total / 2:
            return angle
    return 0.0


# -- lines -> cells ---------------------------------------------------------------------------


def _join_collinear(lines: Sequence[_Line]) -> list[_Line]:
    out: list[_Line] = []
    for ln in sorted(lines, key=lambda s: s.a):
        for i, prev in enumerate(out):
            if abs(prev.pos - ln.pos) <= 0.35 and ln.a - prev.b <= 0.5:
                out[i] = prev._replace(b=max(prev.b, ln.b))
                break
        else:
            out.append(ln)
    return out


def _side_borders(horizontal: Sequence[_Line], vertical: Sequence[_Line]) -> list[_Line]:
    """Borders for tables printed without lines on the left and right."""
    out: list[_Line] = []
    rows = sorted(horizontal)
    for i, top in enumerate(rows):
        for bottom in rows[i + 1 :]:
            if abs(top.a - bottom.a) > 1.5 or abs(top.b - bottom.b) > 1.5:
                continue
            if any(
                v.a <= top.pos + _SNAP_MM
                and v.b >= bottom.pos - _SNAP_MM
                and top.a + 2 < v.pos < top.b - 2
                for v in vertical
            ):
                out += [_Line(x, top.pos, bottom.pos, 0.1) for x in (min(top.a, bottom.a), max(top.b, bottom.b))]
            break
    return out


def _enclosed_rects(horizontal: Sequence[_Line], vertical: Sequence[_Line]) -> list[_Rect]:
    pieces = [LineString([(h.a - _SNAP_MM, h.pos), (h.b + _SNAP_MM, h.pos)]) for h in horizontal]
    pieces += [LineString([(v.pos, v.a - _SNAP_MM), (v.pos, v.b + _SNAP_MM)]) for v in vertical]
    if not pieces:
        return []
    out: list[_Rect] = []
    for face in polygonize(unary_union(pieces)):
        rect = _Rect(*face.bounds)
        if rect.w >= _MIN_CELL_W and rect.h >= _MIN_CELL_H and face.area >= 0.97 * rect.w * rect.h:
            out.append(rect)
    return sorted(out, key=lambda r: (r.y0, r.x0))


def _overlap(a0: float, a1: float, b0: float, b1: float) -> float:
    return max(0.0, min(a1, b1) - max(a0, b0))


class _Sheet:
    """The levelled image with its lines removed, in mm."""

    def __init__(self, gray: np.ndarray, px: float, lines: Sequence[tuple[bool, _Line]]) -> None:
        paper = np.asarray(
            Image.fromarray(gray).resize((max(1, gray.shape[1] // 24), max(1, gray.shape[0] // 24)), Image.Resampling.BOX)
        )
        paper = _slide(_slide(paper, 5, np.maximum).T, 5, np.maximum).T
        light = np.asarray(Image.fromarray(paper).resize(gray.shape[::-1], Image.Resampling.BILINEAR))
        ink = np.where(light > gray, light - gray, 0) >= _INK_CONTRAST
        for level, ln in lines:
            if ln.b - ln.a < _MIN_PRINTED_LINE_MM:
                continue
            lo, hi = int((ln.pos - ln.thick / 2) * px) - 2, math.ceil((ln.pos + ln.thick / 2) * px) + 2
            a, b = max(0, int(ln.a * px) - 2), math.ceil(ln.b * px) + 2
            if level:
                ink[max(0, lo) : hi, a:b] = False
            else:
                ink[a:b, max(0, lo) : hi] = False
        self.px = px
        self.ink = ink
        self.width, self.height = gray.shape[1] / px, gray.shape[0] / px

    def _window(self, r: _Rect) -> np.ndarray:
        p = self.px
        return self.ink[max(0, round(r.y0 * p)) : max(0, round(r.y1 * p)), max(0, round(r.x0 * p)) : max(0, round(r.x1 * p))]

    def _spans(self, used: np.ndarray, offset: float, gap_mm: float) -> list[tuple[float, float]]:
        """Stretches with ink, joined over gaps of up to ``gap_mm``; specks are left out."""
        if not used.any():
            return []
        filled = _fill_gaps(used[None, :], round(gap_mm * self.px))
        return [
            (offset + s / self.px, offset + e / self.px)
            for _, s, e in _runs(filled, 1).tolist()
            if np.count_nonzero(used[s:e]) >= 0.35 * self.px
        ]

    def rows(self, r: _Rect) -> list[_Rect]:
        """Boxes of the printed content in ``r``, one for each row of text."""
        win = self._window(r)
        if np.count_nonzero(win) < 0.12 * self.px**2:  # dust
            return []
        out = []
        for y0, y1 in self._spans(win.any(axis=1), r.y0, 0.7):
            cols = self.columns(_Rect(r.x0, y0, r.x1, y1), 1.0)
            if cols:
                out.append(_Rect(cols[0][0], y0, cols[-1][1], y1))
        return out

    def columns(self, r: _Rect, gap_mm: float) -> list[tuple[float, float]]:
        return self._spans(self._window(r).any(axis=0), r.x0, gap_mm)

    def is_in_text(self, ln: _Line) -> bool:
        """Whether characters touch the line all along: strokes that happen to be in one row."""
        above = self._window(_Rect(ln.a, ln.pos - ln.thick / 2 - 1.2, ln.b, ln.pos - ln.thick / 2 - 0.35))
        below = self._window(_Rect(ln.a, ln.pos + ln.thick / 2 + 0.35, ln.b, ln.pos + ln.thick / 2 + 1.2))
        return any(
            win.size > 0 and win.any(axis=0).mean() > limit for win, limit in ((above, 0.3), (below, 0.08))
        )

    def clear_above(self, x0: float, x1: float, y: float, limit: float) -> float:
        """Height without ink above ``y``, up to ``limit``."""
        win = self._window(_Rect(x0, max(0.0, y - limit), x1, y))
        used = np.nonzero(np.count_nonzero(win, axis=1) >= 2)[0]
        return win.shape[0] / self.px if used.size == 0 else (win.shape[0] - 1 - used[-1]) / self.px


# -- names ------------------------------------------------------------------------------------


class _Texts:
    def __init__(self, chars: Sequence[CharBox], sheet: _Sheet, level: "_Leveller") -> None:
        self.items: list[tuple[str, float, float, float]] = []  # text, x, y, height
        for c in chars:
            x, y = level.to_level((c.x0 + c.x1) / 2 * sheet.width, (c.y0 + c.y1) / 2 * sheet.height)
            self.items.append((c.text, x, y, (c.y1 - c.y0) * sheet.height))

    def within(self, r: _Rect) -> str:
        """Text in reading order without spaces."""
        found = [t for t in self.items if r.x0 <= t[1] <= r.x1 and r.y0 <= t[2] <= r.y1]
        found.sort(key=lambda t: t[2])
        rows: list[list[tuple[str, float, float, float]]] = []
        for t in found:
            if rows and t[2] - rows[-1][0][2] <= 0.5 * max(t[3], 1.0):
                rows[-1].append(t)
            else:
                rows.append([t])
        return "".join(t[0] for row in rows for t in sorted(row, key=lambda t: t[1]))


def _clean_label(text: str) -> str:
    label = text.strip().strip(_LABEL_TRIM)
    # "姓名：张三" style remainders: what stands before the blank is the part after the last sentence
    for mark in "。；;":
        label = label.split(mark)[-1]
    label = label.strip(_LABEL_TRIM)
    for opening, closing in ("（）", "()", "【】", "[]"):
        if label.count(opening) > label.count(closing):
            label += closing  # "简答（作文格）" ends with a bracket of its own
    return label[:20]


# -- cells -> blanks --------------------------------------------------------------------------


def _blank_in_cell(cell: _Cell, is_label: bool, ends_with_colon: bool) -> _Rect | None:
    """Room for writing in a cell that is not empty: after a label or below it."""
    r, ink = cell.rect, cell.ink
    # Below or above the print, or between two printed rows ("备注" on top, "签字" at the bottom)
    edges = [r.y0, *(v for row in ink for v in (row.y0, row.y1)), r.y1]
    top, bottom = max(zip(edges[::2], edges[1::2]), key=lambda band: band[1] - band[0])
    if bottom - top >= max(9.0, 0.5 * r.h):
        band = _Rect(r.x0 + _PAD_MM, top + (0.8 if top > r.y0 else _PAD_MM), r.x1 - _PAD_MM, bottom - _PAD_MM)
        # A label in the middle of a tall cell leaves two such bands; neither is meant for writing
        middle = (ink[0].y0 + ink[-1].y1) / 2
        if len(ink) > 1 or abs(middle - (r.y0 + r.y1) / 2) > 0.15 * r.h:
            return band
    left, right = min(row.x0 for row in ink), max(row.x1 for row in ink)
    room = r.x1 - right
    if len(ink) == 1 and room >= 12.0:
        leads = left - r.x0 <= max(4.0, 0.25 * room)
        if ends_with_colon or (leads and not is_label):
            return _Rect(right + 0.8, r.y0 + _PAD_MM, r.x1 - _PAD_MM, r.y1 - _PAD_MM)
    return None


def _touching(cells: Sequence[_Cell], of: _Cell, side: Literal["left", "right", "above", "below"]) -> _Cell | None:
    r = of.rect
    best: tuple[float, _Cell] | None = None
    for c in cells:
        o = c.rect
        if side in ("above", "below"):
            shared = _overlap(r.x0, r.x1, o.x0, o.x1) / min(r.w, o.w)
            distance = abs(o.y1 - r.y0) if side == "above" else abs(o.y0 - r.y1)
        else:
            shared = _overlap(r.y0, r.y1, o.y0, o.y1) / min(r.h, o.h)
            distance = abs(o.x1 - r.x0) if side == "left" else abs(o.x0 - r.x1)
        if c is not of and shared > 0.6 and distance <= 0.6 and (best is None or shared > best[0]):
            best = (shared, c)
    return best[1] if best else None


def _name_cells(cells: list[_Cell]) -> None:
    """Label of an empty cell: the print to its left, its column header, or both."""

    def walk(cell: _Cell, side: Literal["left", "above"]) -> tuple[str, int]:
        steps, at = 0, _touching(cells, cell, side)
        while at is not None and not at.ink and steps < 200:
            steps, at = steps + 1, _touching(cells, at, side)
        if at is None or (side == "left" and at.rect.h > 1.8 * cell.rect.h):
            return "", steps  # a heading for several rows says nothing about one of them
        return at.label, steps

    names: dict[int, str] = {}
    for i, cell in enumerate(cells):
        if cell.ink or cell.blank is None:
            continue
        row, row_steps = walk(cell, "left")
        column, _ = walk(cell, "above")
        right = _touching(cells, cell, "right")
        # Several blanks in the row: only the column header tells them apart
        shares_row = row_steps > 0 or (right is not None and not right.ink)
        names[i] = f"{row}·{column}" if row and column and shares_row else row or column
    for i, name in names.items():
        cells[i].label = name


def _character_boxes(rects: Sequence[tuple[_Rect, str]]) -> tuple[list[FormField], set[int]]:
    """Rows of equal square boxes become one field; equal rows below each other are joined."""
    rows: list[tuple[list[int], _Rect]] = []
    used: set[int] = set()
    order = sorted(range(len(rects)), key=lambda i: (round(rects[i][0].y0 / 0.6), rects[i][0].x0))
    for i in order:
        r = rects[i][0]
        if not (r.w <= 13.0 and r.h <= 15.0 and 0.6 <= r.w / r.h <= 1.5):
            continue
        ids, whole = rows[-1] if rows else ([], r)
        last = rects[ids[-1]][0] if ids else r
        if (
            ids
            and abs(whole.y0 - r.y0) <= 0.6
            and abs(whole.y1 - r.y1) <= 0.6
            and abs(r.x0 - last.x1) <= 0.6
            and abs(r.w - last.w) <= 0.6
        ):
            rows[-1] = ([*ids, i], whole._replace(x1=r.x1))
        else:
            rows.append(([i], r))
    rows = [row for row in rows if len(row[0]) >= 4]

    out: list[FormField] = []
    while rows:
        ids, whole = rows.pop(0)
        group = [(ids, whole)]
        pitch: float | None = None
        for row in list(rows):
            prev = group[-1][1]
            step = row[1].y0 - prev.y0
            if (
                len(row[0]) == len(ids)
                and abs(row[1].x0 - whole.x0) <= 0.8
                and prev.h - 0.6 <= step <= 1.6 * prev.h
                and (pitch is None or abs(step - pitch) <= 0.5)
            ):
                pitch = step
                group.append(row)
                rows.remove(row)
        if len(group) < 3:  # separate fields, such as two numbers below each other
            rows[:0] = group[1:]
            group = group[:1]
        last = group[-1][1]
        out.append(
            FormField(
                "grid", whole.x0, whole.y0, whole.w, last.y1 - whole.y0,
                name=rects[ids[0]][1], rows=len(group), columns=len(ids),
                pitch_mm=(last.y0 - whole.y0) / (len(group) - 1) if len(group) > 1 else whole.h,
            )
        )
        used.update(i for g in group for i in g[0])
    return out, used


# -- lines -> blanks --------------------------------------------------------------------------


@dataclass
class _Underline:
    rect: _Rect  # room above the line
    y: float
    has_label: bool
    name: str


def _room_above(ln: _Line, x0: float, x1: float, others: Sequence[_Line]) -> float:
    """Distance to the next line above this stretch, as far as one would write."""
    gaps = [
        ln.pos - o.pos - 0.4 for o in others if o.pos < ln.pos - 0.8 and _overlap(x0, x1, o.a, o.b) > 1.0
    ]
    return min([10.0, *gaps])


def _underlines(
    lines: Sequence[_Line], sheet: _Sheet, cells: Sequence[_Cell], texts: _Texts
) -> list[_Underline]:
    out: list[_Underline] = []
    printed_lines = [ln for ln in lines if ln.b - ln.a >= _MIN_PRINTED_LINE_MM]
    all_lines = sorted(ln for ln in printed_lines if not sheet.is_in_text(ln))
    for ln in all_lines:
        if ln.b - ln.a < _MIN_BLANK_LINE_MM:
            continue
        on_border = sum(
            _overlap(ln.a, ln.b, c.rect.x0, c.rect.x1)
            for c in cells
            if min(abs(c.rect.y0 - ln.pos), abs(c.rect.y1 - ln.pos)) <= 0.8
        )
        if on_border > 0.4 * (ln.b - ln.a):
            continue
        room = _room_above(ln, ln.a, ln.b, all_lines)
        bottom = ln.pos - ln.thick / 2 - 0.4
        if room < 3.6 or bottom < 4.0:
            continue
        look = min(room, 5.0)
        printed = sheet.columns(_Rect(ln.a, bottom - look, ln.b, bottom), 2.0)
        spans, x = [], ln.a
        for x0, x1 in [*printed, (ln.b, ln.b)]:
            if x0 - x >= _MIN_BLANK_LINE_MM:
                spans.append((x, x0))
            x = x1
        blank = sum(b - a for a, b in spans)
        # Print along most of a line makes it an underlined heading or a rule under the page header
        if blank < 0.5 * (ln.b - ln.a):
            continue
        if ln.pos < 0.09 * sheet.height or ln.pos > 0.94 * sheet.height:
            if ln.b - ln.a > 0.6 * sheet.width:
                continue
        for a, b in spans:
            x0, x1 = a + (0.8 if a > ln.a else 0.2), b - (0.8 if b < ln.b else 0.2)
            height = _room_above(ln, x0, x1, printed_lines)
            height = min(height, sheet.clear_above(x0, x1, bottom, max(height, 0.5)))
            if height < 3.6:
                continue
            before = max(
                [0.0, *(o.b for o in all_lines if abs(o.pos - ln.pos) < 2.0 and o.b <= ln.a + 0.5)]
                if a == ln.a
                else [ln.a]
            )
            beside = _Rect(max(before, x0 - 45.0), bottom - 5.0, x0, bottom + 1.2)
            ink = sheet.columns(beside, 3.5)
            has_label = bool(ink) and x0 - ink[-1][1] <= 6.0
            name = _clean_label(texts.within(beside._replace(x0=ink[-1][0] - 0.5))) if has_label else ""
            out.append(_Underline(_Rect(x0, bottom - height, x1, bottom), ln.pos, has_label, name))
    return out


def _join_ruled(found: list[_Underline]) -> list[FormField]:
    """Evenly spaced lines below each other, without labels of their own, are one text area."""
    out: list[FormField] = []
    rest = sorted(found, key=lambda u: (u.y, u.rect.x0))
    while rest:
        first = rest.pop(0)
        group, pitch = [first], None
        for u in list(rest):
            step = u.y - group[-1].y
            # The first line may start after its label, all others start at the left
            same_right = abs(u.rect.x1 - first.rect.x1) <= 1.5
            left = group[1].rect.x0 if len(group) > 1 else u.rect.x0
            if (
                same_right
                and not u.has_label
                and abs(u.rect.x0 - left) <= 1.5
                and u.rect.x0 <= first.rect.x0 + 1.5
                and 4.5 <= step <= 20.0
                and (pitch is None or abs(step - pitch) <= 0.6)
            ):
                pitch = step
                group.append(u)
                rest.remove(u)
        if len(group) > 1 and group[1].rect.x0 < first.rect.x0 - 1.5:
            # A label takes up the start of the first line: it stays separate from the full lines
            rest[:0] = group[1:]
            group = [first]
        if len(group) >= 3 and pitch is not None:
            pitch = (group[-1].y - first.y) / (len(group) - 1)
            x0, x1 = max(u.rect.x0 for u in group), min(u.rect.x1 for u in group)
            out.append(
                FormField(
                    "lines", x0, first.y - pitch, x1 - x0, pitch * len(group),
                    name=first.name, rows=len(group), pitch_mm=pitch,
                )
            )
        else:
            rest[:0] = group[1:]
            r = first.rect
            out.append(FormField("line", r.x0, r.y0, r.w, r.h, first.name))
    return out


# -- whole sheet ------------------------------------------------------------------------------


class _Leveller:
    """Between the sheet as it is and the sheet with its lines level, in mm."""

    def __init__(self, deg: float, width: float, height: float) -> None:
        self.cos, self.sin = math.cos(math.radians(deg)), math.sin(math.radians(deg))
        self.cx, self.cy = width / 2, height / 2

    def to_level(self, x: float, y: float) -> tuple[float, float]:
        dx, dy = x - self.cx, y - self.cy
        return self.cx + self.cos * dx + self.sin * dy, self.cy - self.sin * dx + self.cos * dy

    def to_sheet(self, x: float, y: float) -> tuple[float, float]:
        dx, dy = x - self.cx, y - self.cy
        return self.cx + self.cos * dx - self.sin * dy, self.cy + self.sin * dx + self.cos * dy


def _unique_names(fields: list[FormField]) -> list[FormField]:
    seen: dict[str, int] = {}
    out = []
    for f in fields:
        seen[f.name] = seen.get(f.name, 0) + 1
        if f.name and seen[f.name] > 1:
            f = replace(f, name=f"{f.name} {seen[f.name]}")
        out.append(f)
    return out


def detect_form_fields(
    image: Image.Image, width_mm: float, height_mm: float, chars: Sequence[CharBox] = ()
) -> FormFields:
    """Blanks on a sheet of the given size, in reading order. Coordinates are on that sheet, in mm."""
    # One scale for both directions keeps angles right even if the image is stretched onto the sheet
    size = (max(32, round(width_mm * _PX_PER_MM)), max(32, round(height_mm * _PX_PER_MM)))
    scaled = image.convert("L").resize(size, Image.Resampling.BOX if image.width > size[0] else Image.Resampling.BICUBIC)
    px = _PX_PER_MM

    skew = _estimate_skew(np.asarray(scaled), px)
    if abs(skew) < 0.12:
        skew = 0.0
    else:
        scaled = scaled.rotate(skew, Image.Resampling.BICUBIC, fillcolor=255)
    gray = np.asarray(scaled)
    width, height = size[0] / px, size[1] / px
    level = _Leveller(skew, width, height)

    def in_mm(lines: Sequence[_Line]) -> list[_Line]:
        return [_Line(*(v / px for v in ln)) for ln in lines]

    solid = _solid_lines(gray, px)
    horizontal = _join_collinear(in_mm(solid))
    vertical = _join_collinear(in_mm(_solid_lines(gray.T, px)))
    dotted = in_mm(_dotted_lines(gray, px, solid))
    sheet = _Sheet(
        gray, px, [(True, ln) for ln in (*horizontal, *dotted)] + [(False, ln) for ln in vertical]
    )
    texts = _Texts(chars, sheet, level)

    rects = _enclosed_rects(horizontal, [*vertical, *_side_borders(horizontal, vertical)])
    cells = [_Cell(r, sheet.rows(_Rect(r.x0 + 0.5, r.y0 + 0.5, r.x1 - 0.5, r.y1 - 0.5))) for r in rects]
    for cell in cells:
        r = cell.rect
        if cell.ink:
            cell.label = _clean_label(texts.within(r))
        # A frame around other cells or around the whole page is not a cell to write in
        elif not any(c is not cell and _inside(c.rect, r) for c in cells):
            cell.blank = _Rect(r.x0 + _PAD_MM, r.y0 + _PAD_MM, r.x1 - _PAD_MM, r.y1 - _PAD_MM)
    underlines = _underlines([*horizontal, *dotted], sheet, cells, texts)
    for cell in cells:
        if any(_inside(u.rect, cell.rect) for u in underlines):
            cell.blank = None  # its blanks are the underlines
            continue
        if not cell.ink or any(c is not cell and _inside(c.rect, cell.rect) for c in cells):
            continue
        # The print names an empty cell next to it or, as a column header, the ones below it
        sides = (_touching(cells, cell, "right"), _touching(cells, cell, "below"))
        colon = texts.within(cell.rect).endswith(("：", ":"))
        cell.blank = _blank_in_cell(cell, any(c is not None and not c.ink for c in sides), colon)
        if cell.blank is not None:
            before = texts.within(cell.rect._replace(y1=max(cell.blank.y0, cell.ink[0].y1)))
            cell.label = _clean_label(before) or cell.label
    _name_cells(cells)

    boxes, boxed = _character_boxes([(c.rect, c.label) if c.blank and not c.ink else (_Rect(0, 0, 99, 1), "") for c in cells])
    fields = boxes + _join_ruled(underlines)
    fields += [
        FormField("cell", c.blank.x0, c.blank.y0, c.blank.w, c.blank.h, c.label)
        for i, c in enumerate(cells)
        if c.blank is not None and i not in boxed and c.blank.w >= 4.0 and c.blank.h >= 3.0
    ]
    fields = [f if f.name else replace(f, name=_heading(f, texts)) for f in fields]
    fields = _reading_order(fields)
    placed = []
    for f in _unique_names(fields[:MAX_FIELDS]):
        cx, cy = level.to_sheet(f.x_mm + f.width_mm / 2, f.y_mm + f.height_mm / 2)
        x, y = max(0.0, cx - f.width_mm / 2), max(0.0, cy - f.height_mm / 2)
        placed.append(
            replace(
                f, x_mm=round(x, 2), y_mm=round(y, 2), width_mm=round(f.width_mm, 2), height_mm=round(f.height_mm, 2)
            )
        )
    return FormFields(placed, round(skew, 2), len(fields) > MAX_FIELDS)


def _heading(f: FormField, texts: _Texts) -> str:
    """Text before a row of boxes, or else right above a larger area."""
    if f.kind not in ("grid", "lines"):
        return ""
    first_row = f.height_mm / f.rows
    before = texts.within(_Rect(f.x_mm - 45.0, f.y_mm, f.x_mm - 0.3, f.y_mm + first_row))
    above = _Rect(f.x_mm - 2.0, f.y_mm - 8.0, f.x_mm + f.width_mm, f.y_mm + (0.0 if f.kind == "grid" else 1.0))
    return _clean_label(before) or _clean_label(texts.within(above))


def _inside(inner: _Rect, outer: _Rect) -> bool:
    return (
        inner.x0 >= outer.x0 - 0.3
        and inner.y0 >= outer.y0 - 0.3
        and inner.x1 <= outer.x1 + 0.3
        and inner.y1 <= outer.y1 + 0.3
    )


def _reading_order(fields: list[FormField]) -> list[FormField]:
    """Top to bottom, and left to right among those that start at about the same height."""
    out: list[FormField] = []
    row: list[FormField] = []
    for f in sorted(fields, key=lambda f: f.y_mm + min(f.height_mm, 8.0) / 2):
        middle = f.y_mm + min(f.height_mm, 8.0) / 2
        if row and middle - (row[0].y_mm + min(row[0].height_mm, 8.0) / 2) > 3.0:
            out += sorted(row, key=lambda f: f.x_mm)
            row = []
        row.append(f)
    return out + sorted(row, key=lambda f: f.x_mm)


def load_pdf_chars(path: Path, page_index: int) -> list[CharBox]:
    with fitz.open(str(path)) as pdf:
        return pdf_page_chars(pdf[page_index]) if page_index < len(pdf) else []
