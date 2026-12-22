"""Procedural single-line vector geometry for mathematical structures (in em coordinates, y-down).

Coordinate convention:
- Horizontal x increases to the right; x = 0 is the left edge of the structure.
- Vertical y increases downward; y = 0 is the math baseline, negative y is above baseline,
  positive y is below baseline.
"""

from __future__ import annotations

import math
import numpy as np


def make_fraction_bar(
    width_em: float,
    axis_y_em: float,
    rng: np.random.Generator,
) -> list[np.ndarray]:
    """Single-line hand-drawn horizontal fraction bar centered at `y = -axis_y_em`."""
    w = max(0.25, float(width_em))
    n = 8
    xs = np.linspace(0.0, w, n)
    phase = float(rng.uniform(0.0, 2.0 * math.pi))
    amp = 0.008
    ys = np.full(n, -float(axis_y_em), dtype=np.float64) + amp * np.sin(
        np.linspace(0.0, math.pi, n) + phase
    ) * np.sin(np.linspace(0.0, math.pi, n))
    return [np.column_stack((xs, ys))]


def make_radical(
    body_w_em: float,
    body_h_em: float,
    body_d_em: float,
    gap_em: float = 0.12,
) -> tuple[list[np.ndarray], float, float]:
    """Single-line continuous radical/sqrt polyline.

    Returns `(strokes_em, left_advance_em, top_y_em)` where `top_y_em < 0` is the y coordinate
    of the vinculum (top bar). The radicand starts at `x = left_advance_em`.
    """
    hook_w = 0.52
    top_y = -(max(0.72, body_h_em) + gap_em)
    bot_y = max(0.14, body_d_em + 0.06)
    mid_y = top_y + 0.58 * (bot_y - top_y)
    right_x = hook_w + max(0.3, body_w_em) + 0.08

    pts = np.array(
        [
            [0.02, mid_y + 0.06],
            [0.14, mid_y - 0.05],
            [0.27, bot_y],
            [hook_w, top_y],
            [right_x, top_y],
        ],
        dtype=np.float64,
    )
    return [pts], hook_w, top_y


def _cubic(p0: np.ndarray, p1: np.ndarray, p2: np.ndarray, p3: np.ndarray, steps: int = 10) -> np.ndarray:
    t = np.linspace(0.0, 1.0, steps + 1)[:, None]
    mt = 1.0 - t
    return (mt**3) * p0 + 3.0 * (mt**2) * t * p1 + 3.0 * mt * (t**2) * p2 + (t**3) * p3


def make_delimiter(
    delim: str,
    height_em: float,
    depth_em: float,
    axis_height_em: float = 0.25,
    min_half_height_em: float = 0.55,
) -> tuple[list[np.ndarray], float]:
    """Generate stretchy single-line delimiter covering `[-height_em, +depth_em]`.

    Returns `(strokes_em, width_em)`.
    """
    if delim in {"", "."}:
        return [], 0.08

    # Symmetrize slightly around math axis (-axis_height_em)
    center_y = -axis_height_em
    half_h = max(min_half_height_em, height_em - axis_height_em, depth_em + axis_height_em)
    y_top = center_y - half_h
    y_bot = center_y + half_h
    total_h = y_bot - y_top
    w = 0.22 + 0.07 * math.log2(max(1.0, total_h))

    if delim in {"(", ")"}:
        steps = 16
        t = np.linspace(0.0, 1.0, steps + 1)
        # Elliptical arc bulging outward
        ys = y_top + t * total_h
        bulge = np.sin(math.pi * t)
        if delim == "(":
            xs = (w * 0.85) - (w * 0.65) * bulge
        else:
            xs = (w * 0.15) + (w * 0.65) * bulge
        return [np.column_stack((xs, ys))], w

    if delim in {"[", "]"}:
        r = 0.025
        if delim == "[":
            pts = np.array(
                [
                    [w * 0.88, y_top],
                    [w * 0.22 + r, y_top],
                    [w * 0.22, y_top + r],
                    [w * 0.22, y_bot - r],
                    [w * 0.22 + r, y_bot],
                    [w * 0.88, y_bot],
                ],
                dtype=np.float64,
            )
        else:
            pts = np.array(
                [
                    [w * 0.12, y_top],
                    [w * 0.78 - r, y_top],
                    [w * 0.78, y_top + r],
                    [w * 0.78, y_bot - r],
                    [w * 0.78 - r, y_bot],
                    [w * 0.12, y_bot],
                ],
                dtype=np.float64,
            )
        return [pts], w

    if delim in {"{", r"\{", "}", r"\}"}:
        bw = w * 1.25
        if delim in {"{", r"\{"}:
            top_curve = _cubic(
                np.array([bw * 0.88, y_top]),
                np.array([bw * 0.42, y_top]),
                np.array([bw * 0.52, center_y - 0.08]),
                np.array([bw * 0.12, center_y]),
                steps=9,
            )
            bot_curve = _cubic(
                np.array([bw * 0.12, center_y]),
                np.array([bw * 0.52, center_y + 0.08]),
                np.array([bw * 0.42, y_bot]),
                np.array([bw * 0.88, y_bot]),
                steps=9,
            )
        else:
            top_curve = _cubic(
                np.array([bw * 0.12, y_top]),
                np.array([bw * 0.58, y_top]),
                np.array([bw * 0.48, center_y - 0.08]),
                np.array([bw * 0.88, center_y]),
                steps=9,
            )
            bot_curve = _cubic(
                np.array([bw * 0.88, center_y]),
                np.array([bw * 0.48, center_y + 0.08]),
                np.array([bw * 0.58, y_bot]),
                np.array([bw * 0.12, y_bot]),
                steps=9,
            )
        pts = np.vstack([top_curve, bot_curve[1:]])
        return [pts], bw

    if delim in {"|", r"\vert", r"\lvert", r"\rvert"}:
        vw = 0.22
        pts = np.array([[vw * 0.5, y_top], [vw * 0.5, y_bot]], dtype=np.float64)
        return [pts], vw

    if delim in {r"\|", r"\Vert", r"\lVert", r"\rVert", "‖"}:
        vw = 0.34
        s1 = np.array([[vw * 0.30, y_top], [vw * 0.30, y_bot]], dtype=np.float64)
        s2 = np.array([[vw * 0.70, y_top], [vw * 0.70, y_bot]], dtype=np.float64)
        return [s1, s2], vw

    if delim in {r"\lfloor", "⌊", r"\lceil", "⌈"}:
        x_stem, x_tip = w * 0.22, w * 0.88
    elif delim in {r"\rfloor", "⌋", r"\rceil", "⌉"}:
        x_stem, x_tip = w * 0.78, w * 0.12
    else:
        x_stem = x_tip = 0.0
    if x_stem > 0.0:
        if delim in {r"\lfloor", "⌊", r"\rfloor", "⌋"}:
            pts = np.array([[x_stem, y_top], [x_stem, y_bot], [x_tip, y_bot]], dtype=np.float64)
        else:
            pts = np.array([[x_tip, y_top], [x_stem, y_top], [x_stem, y_bot]], dtype=np.float64)
        return [pts], w

    if delim == "/":
        return [np.array([[w * 0.92, y_top], [w * 0.08, y_bot]], dtype=np.float64)], w

    if delim in {r"\langle", "⟨", "<"}:
        pts = np.array([[w * 0.88, y_top], [w * 0.15, center_y], [w * 0.88, y_bot]], dtype=np.float64)
        return [pts], w

    if delim in {r"\rangle", "⟩", ">"}:
        pts = np.array([[w * 0.12, y_top], [w * 0.85, center_y], [w * 0.12, y_bot]], dtype=np.float64)
        return [pts], w

    # Default fallback: vertical bar
    return [np.array([[w * 0.5, y_top], [w * 0.5, y_bot]], dtype=np.float64)], w


def _single_integral_stroke(x_offset: float, total_h: float, center_y: float) -> np.ndarray:
    """Smooth parametric S-curve integral sign centered vertically at `center_y`."""
    half_h = 0.5 * total_h
    w = 0.48 if total_h > 1.7 else 0.36
    # Top hook -> slanted stem -> bottom hook
    p0 = np.array([x_offset + w * 0.96, center_y - half_h * 0.82])
    p1 = np.array([x_offset + w * 0.84, center_y - half_h * 1.06])
    p2 = np.array([x_offset + w * 0.58, center_y - half_h * 0.96])
    p3 = np.array([x_offset + w * 0.54, center_y - half_h * 0.42])

    p4 = np.array([x_offset + w * 0.46, center_y + half_h * 0.42])
    p5 = np.array([x_offset + w * 0.42, center_y + half_h * 0.96])
    p6 = np.array([x_offset + w * 0.16, center_y + half_h * 1.06])
    p7 = np.array([x_offset + w * 0.04, center_y + half_h * 0.82])

    top = _cubic(p0, p1, p2, p3, steps=8)
    mid = np.linspace(p3, p4, 6)
    bot = _cubic(p4, p5, p6, p7, steps=8)
    return np.vstack([top, mid[1:], bot[1:]])


def _cup_stroke(x0: float, x1: float, y_top: float, y_bot: float) -> np.ndarray:
    """Single-stroke `∪`: straight sides joined by a half-ellipse bowl."""
    cx, rx = 0.5 * (x0 + x1), 0.5 * (x1 - x0)
    ry = min(rx, 0.6 * (y_bot - y_top))
    th = np.linspace(math.pi, 0.0, 13)
    bowl = np.column_stack((cx + rx * np.cos(th), y_bot - ry + ry * np.sin(th)))
    return np.vstack([[x0, y_top], bowl, [x1, y_top]])


def _line(*pts: tuple[float, float]) -> np.ndarray:
    return np.array(pts, dtype=np.float64)


def _subset_stroke(y_top: float, y_bot: float) -> np.ndarray:
    """Single-stroke `⊂` spanning `x` in [0.06, 0.56]."""
    side = _cup_stroke(y_top, y_bot, -0.56, -0.06)
    return np.column_stack((-side[:, 1], side[:, 0]))


def _mirror_x(strokes: list[np.ndarray], width_em: float) -> list[np.ndarray]:
    return [np.column_stack((width_em - s[:, 0], s[:, 1])) for s in strokes]


def make_symbol(ch: str) -> tuple[list[np.ndarray], float] | None:
    """Procedural geometry for math symbols that writer fonts rarely contain.

    Coordinates are em units with the baseline at `y = 0`; the shapes are centred on the math
    axis. Returns `(strokes_em, width_em)`, or `None` when `ch` has no procedural form.
    """
    a = -0.25  # math axis
    if ch == "≡":
        return [_line((0.06, a + dy), (0.56, a + dy)) for dy in (-0.15, 0.0, 0.15)], 0.62
    if ch == "∓":
        return [
            _line((0.06, a - 0.24), (0.54, a - 0.24)),
            _line((0.06, a + 0.06), (0.54, a + 0.06)),
            _line((0.30, a - 0.16), (0.30, a + 0.28)),
        ], 0.60
    if ch in "≪≫":
        w = 0.82
        strokes = [
            _line((x + 0.38, a - 0.22), (x, a), (x + 0.38, a + 0.22)) for x in (0.06, 0.38)
        ]
        return (strokes if ch == "≪" else _mirror_x(strokes, w)), w
    if ch == "∝":
        # Open-ended loop: upper right tail, round the left bowl, lower right tail
        upper = _cubic(
            np.array([0.62, a - 0.16]), np.array([0.44, a - 0.16]),
            np.array([0.40, a + 0.16]), np.array([0.21, a + 0.16]),
        )
        bowl = _cubic(
            np.array([0.21, a + 0.16]), np.array([0.01, a + 0.16]),
            np.array([0.01, a - 0.16]), np.array([0.21, a - 0.16]),
        )
        lower = _cubic(
            np.array([0.21, a - 0.16]), np.array([0.40, a - 0.16]),
            np.array([0.44, a + 0.16]), np.array([0.62, a + 0.16]),
        )
        return [np.vstack([upper, bowl[1:], lower[1:]])], 0.68
    if ch in "∪∩":
        cup = _cup_stroke(0.06, 0.54, a - 0.30, a + 0.28)
        if ch == "∩":
            cup[:, 1] = 2.0 * a - cup[:, 1]
        return [cup], 0.60
    if ch in "⊂⊃":
        strokes = [_subset_stroke(a - 0.22, a + 0.22)]
        return (strokes if ch == "⊂" else _mirror_x(strokes, 0.62)), 0.62
    if ch in "⊆⊇":
        strokes = [_subset_stroke(a - 0.30, a + 0.10), _line((0.06, a + 0.26), (0.56, a + 0.26))]
        return (strokes if ch == "⊆" else _mirror_x(strokes, 0.62)), 0.62
    if ch == "∉":
        return [
            _subset_stroke(a - 0.22, a + 0.22),
            _line((0.08, a), (0.50, a)),
            _line((0.46, a - 0.34), (0.18, a + 0.34)),
        ], 0.62
    if ch == "↔":
        return [
            _line((0.06, a), (0.84, a)),
            _line((0.20, a - 0.12), (0.06, a), (0.20, a + 0.12)),
            _line((0.70, a - 0.12), (0.84, a), (0.70, a + 0.12)),
        ], 0.90
    if ch == "⇒":
        return [
            _line((0.06, a - 0.08), (0.74, a - 0.08)),
            _line((0.06, a + 0.08), (0.74, a + 0.08)),
            _line((0.64, a - 0.20), (0.84, a), (0.64, a + 0.20)),
        ], 0.90
    if ch == "⇔":
        return [
            _line((0.18, a - 0.08), (0.82, a - 0.08)),
            _line((0.18, a + 0.08), (0.82, a + 0.08)),
            _line((0.26, a - 0.20), (0.06, a), (0.26, a + 0.20)),
            _line((0.74, a - 0.20), (0.94, a), (0.74, a + 0.20)),
        ], 1.00
    if ch == "∇":
        return [_line((0.06, -0.66), (0.62, -0.66), (0.34, 0.0), (0.06, -0.66))], 0.68
    return None


def make_horizontal_brace(width_em: float, y_em: float, up: bool) -> list[np.ndarray]:
    """Brace spanning `[0, width_em]` from its open side at `y_em` to a tip 0.2 em away."""
    w = max(0.4, float(width_em))
    vertical, _ = make_delimiter("{", 0.5 * w, 0.5 * w, 0.0, min_half_height_em=0.2)
    pts = vertical[0]
    # Depth runs from the tip (min x) to the open ends (max x); normalise it to 0.2 em.
    depth = (pts[:, 0].max() - pts[:, 0]) / (pts[:, 0].max() - pts[:, 0].min()) * 0.2
    return [np.column_stack((pts[:, 1] + 0.5 * w, y_em - depth if up else y_em + depth))]


def make_big_operator(
    op_cmd: str,
    display: bool,
    axis_height_em: float = 0.25,
) -> tuple[list[np.ndarray], float, float, float]:
    """Generate procedural single-line large operators (`\\sum`, `\\prod`, `\\int`, `\\iint`, `\\oint`).

    Returns `(strokes_em, width_em, height_em, depth_em)`.
    """
    center_y = -axis_height_em

    if op_cmd in {r"\int", r"\iint", r"\oint"}:
        total_h = 2.10 if display else 1.38
        half_h = 0.5 * total_h
        w_one = 0.52 if display else 0.40
        if op_cmd == r"\int":
            strokes = [_single_integral_stroke(0.0, total_h, center_y)]
            width = w_one
        elif op_cmd == r"\iint":
            gap = 0.28 if display else 0.22
            strokes = [
                _single_integral_stroke(0.0, total_h, center_y),
                _single_integral_stroke(gap, total_h, center_y),
            ]
            width = w_one + gap
        else:  # \oint
            s_int = _single_integral_stroke(0.0, total_h, center_y)
            th = np.linspace(0.0, 2.0 * math.pi, 18)
            rx = w_one * 0.42
            ry = total_h * 0.14
            loop = np.column_stack((w_one * 0.50 + rx * np.cos(th), center_y + ry * np.sin(th)))
            strokes = [s_int, loop]
            width = w_one
        height = max(0.0, -(center_y - half_h))
        depth = max(0.0, center_y + half_h)
        return strokes, width, height, depth

    if op_cmd == r"\sum":
        scale = 1.48 if display else 1.05
        half_h = 0.52 * scale
        w = 0.72 * scale
        y_top = center_y - half_h
        y_bot = center_y + half_h
        pts = np.array(
            [
                [w * 0.94, y_top + 0.12 * scale],
                [w * 0.90, y_top],
                [w * 0.06, y_top],
                [w * 0.50, center_y],
                [w * 0.06, y_bot],
                [w * 0.92, y_bot],
                [w * 0.96, y_bot - 0.12 * scale],
            ],
            dtype=np.float64,
        )
        return [pts], w, max(0.0, -y_top), max(0.0, y_bot)

    if op_cmd == r"\prod":
        scale = 1.45 if display else 1.05
        half_h = 0.50 * scale
        w = 0.76 * scale
        y_top = center_y - half_h
        y_bot = center_y + half_h
        top_bar = np.array([[w * 0.05, y_top], [w * 0.95, y_top]], dtype=np.float64)
        left_leg = np.array([[w * 0.24, y_top], [w * 0.24, y_bot]], dtype=np.float64)
        right_leg = np.array([[w * 0.76, y_top], [w * 0.76, y_bot]], dtype=np.float64)
        return [top_bar, left_leg, right_leg], w, max(0.0, -y_top), max(0.0, y_bot)

    if op_cmd in {r"\bigcup", r"\bigcap"}:
        scale = 1.45 if display else 1.05
        half_h = 0.50 * scale
        w = 0.80 * scale
        cup = _cup_stroke(0.08 * scale, 0.72 * scale, center_y - half_h, center_y + half_h)
        if op_cmd == r"\bigcap":
            cup[:, 1] = 2.0 * center_y - cup[:, 1]
        return [cup], w, max(0.0, half_h - center_y), max(0.0, center_y + half_h)

    # Fallback
    return [], 0.5, 0.7, 0.2


def make_accent(cmd: str, width_em: float, top_y_em: float, bot_y_em: float) -> list[np.ndarray]:
    """Generate single-line accents (`\\overline`, `\\underline`, `\\hat`, `\\bar`, `\\vec`, `\\tilde`, `\\dot`, `\\ddot`)."""
    w = max(0.28, width_em)
    cx = 0.5 * w
    y = top_y_em - 0.10

    if cmd == r"\overline":
        return [np.array([[0.0, y], [w, y]], dtype=np.float64)]
    if cmd == r"\underline":
        uy = bot_y_em + 0.10
        return [np.array([[0.0, uy], [w, uy]], dtype=np.float64)]
    if cmd == r"\bar":
        hw = min(w * 0.45, 0.26)
        return [np.array([[cx - hw, y], [cx + hw, y]], dtype=np.float64)]
    if cmd == r"\hat":
        hw = min(w * 0.42, 0.24)
        return [np.array([[cx - hw, y + 0.04], [cx, y - 0.12], [cx + hw, y + 0.04]], dtype=np.float64)]
    if cmd == r"\tilde":
        xs = np.linspace(cx - min(w * 0.45, 0.28), cx + min(w * 0.45, 0.28), 9)
        ys = y - 0.06 * np.sin(np.linspace(0.0, 2.0 * math.pi, 9))
        return [np.column_stack((xs, ys))]
    if cmd == r"\vec":
        x0 = max(0.0, cx - max(w * 0.45, 0.22))
        x1 = min(w + 0.08, cx + max(w * 0.45, 0.22))
        shaft = np.array([[x0, y - 0.03], [x1, y - 0.03]], dtype=np.float64)
        head = np.array([[x1 - 0.12, y - 0.11], [x1, y - 0.03], [x1 - 0.12, y + 0.05]], dtype=np.float64)
        return [shaft, head]
    if cmd == r"\dot":
        return [np.array([[cx - 0.02, y - 0.03], [cx + 0.02, y - 0.03]], dtype=np.float64)]
    if cmd == r"\ddot":
        return [
            np.array([[cx - 0.10, y - 0.03], [cx - 0.06, y - 0.03]], dtype=np.float64),
            np.array([[cx + 0.06, y - 0.03], [cx + 0.10, y - 0.03]], dtype=np.float64),
        ]
    return []
