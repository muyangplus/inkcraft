"""Direction-aware coherent point drift: register ordered template strokes onto a scanned skeleton.

Nearest-neighbour TPS snaps template points to whichever ink is closest, so in dense glyphs a stroke
is pulled onto its neighbour. Here every template point is matched softly to all skeleton points,
weighted by how well the local stroke directions agree, and the match sharpens as the fit improves.
"""

from __future__ import annotations

from typing import Sequence

import numpy as np

from hwbuilder.blas_threads import single_blas_thread
from hwbuilder.skel_tps import _normalize_point_set, sample_polyline_fixed

_MAX_SKELETON_POINTS = 360
_MAX_TEMPLATE_POINTS = 170
_ITERATIONS = 45
_SMOOTH_WIDTH = 0.20
_STIFFNESS = 100.0
_OUTLIERS = 0.05
_DIRECTION_WEIGHT = 1.0


def _pairwise_d2(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    return np.maximum((a * a).sum(1)[:, None] + (b * b).sum(1)[None, :] - 2.0 * a @ b.T, 0.0)


def _cloud_directions(pts: np.ndarray, radius: float = 0.035) -> tuple[np.ndarray, np.ndarray]:
    """Unoriented local direction of each skeleton point and how line-like its surroundings are."""
    near = (_pairwise_d2(pts, pts) <= radius * radius).astype(np.float64)
    count = near.sum(1)
    mean = near @ pts / count[:, None]
    xx = near @ (pts[:, 0] ** 2) / count - mean[:, 0] ** 2
    yy = near @ (pts[:, 1] ** 2) / count - mean[:, 1] ** 2
    xy = near @ (pts[:, 0] * pts[:, 1]) / count - mean[:, 0] * mean[:, 1]
    angle = 0.5 * np.arctan2(2.0 * xy, xx - yy)
    line = np.sqrt((xx - yy) ** 2 + 4.0 * xy**2) / np.maximum(xx + yy, 1e-12)
    return np.column_stack([np.cos(angle), np.sin(angle)]), np.clip(line, 0.0, 1.0)


def _stroke_directions(strokes: Sequence[np.ndarray]) -> np.ndarray:
    tangents = [np.gradient(s, axis=0) for s in strokes]
    stacked = np.vstack(tangents)
    return stacked / np.maximum(np.linalg.norm(stacked, axis=1, keepdims=True), 1e-9)


@single_blas_thread()
def align_template_cpd(
    skel_points_xy: np.ndarray,
    template_strokes: Sequence[np.ndarray],
) -> tuple[list[np.ndarray], float]:
    """Return template strokes moved onto the skeleton (image pixels) and the mean residual."""
    tpl = [np.asarray(s, dtype=np.float64) for s in template_strokes if len(s) >= 2]
    if len(skel_points_xy) < 4 or not tpl:
        return [], 1.0

    skel, skel_origin, skel_scale = _normalize_point_set(skel_points_xy.astype(np.float64))
    if len(skel) > _MAX_SKELETON_POINTS:
        # A random subset keeps the density even; the row-major order of the pixels would not
        pick = np.random.default_rng(0).permutation(len(skel))[:_MAX_SKELETON_POINTS]
        sub = skel[np.sort(pick)]
    else:
        sub = skel
    _, tpl_origin, tpl_scale = _normalize_point_set(np.vstack(tpl))
    norm = [(s - tpl_origin) / tpl_scale for s in tpl]

    lengths = np.array([np.hypot(*np.diff(s, axis=0).T).sum() for s in norm])
    budget = _MAX_TEMPLATE_POINTS / max(float(lengths.sum()), 1e-6)
    counts = np.clip(np.rint(lengths * min(budget, 36.0)).astype(int), 5, 40)
    dense = [sample_polyline_fixed(s, int(n)) for s, n in zip(norm, counts)]
    splits = np.cumsum(counts)[:-1]
    base = np.vstack(dense)

    skel_dir, skel_line = _cloud_directions(sub)
    kernel = np.exp(-_pairwise_d2(base, base) / (2.0 * _SMOOTH_WIDTH**2))
    moved = base.copy()
    sigma2 = 0.012
    n_tpl, n_skel = len(base), len(sub)

    for _ in range(_ITERATIONS):
        d2 = _pairwise_d2(moved, sub)
        cos2 = (_stroke_directions(np.split(moved, splits)) @ skel_dir.T) ** 2
        score = np.exp(-d2 / (2.0 * sigma2) - _DIRECTION_WEIGHT * skel_line[None, :] * (1.0 - cos2))
        noise = 2.0 * np.pi * sigma2 * _OUTLIERS / (1.0 - _OUTLIERS) * n_tpl / n_skel
        resp = score / (score.sum(0, keepdims=True) + noise + 1e-12)
        mass = resp.sum(1)
        # (diag(mass) K + stiffness * sigma2 * I) w = resp @ skeleton - diag(mass) @ base
        lhs = mass[:, None] * kernel + (_STIFFNESS * sigma2 + 1e-9) * np.eye(n_tpl)
        moved = base + kernel @ np.linalg.solve(lhs, resp @ sub - mass[:, None] * base)
        d2 = _pairwise_d2(moved, sub)
        new_sigma2 = float((resp * d2).sum() / max(2.0 * float(resp.sum()), 1e-9))
        new_sigma2 = min(max(new_sigma2, 2e-5), sigma2 * 0.97)
        if sigma2 - new_sigma2 < 1e-7:
            break
        sigma2 = new_sigma2

    # Settle onto the full skeleton, but only onto ink that runs the same way as the stroke
    full_dir, full_line = _cloud_directions(skel) if len(skel) <= 1500 else (None, None)
    d2 = _pairwise_d2(moved, skel)
    cost = d2.copy()
    if full_dir is not None:
        cos2 = (_stroke_directions(np.split(moved, splits)) @ full_dir.T) ** 2
        cost += 0.004 * full_line[None, :] * (1.0 - cos2)
    nearest = np.argmin(cost, axis=1)
    gap = np.sqrt(d2[np.arange(n_tpl), nearest])
    pull = np.where(gap <= 0.035, 0.8, 0.0)[:, None]
    snapped = moved + pull * (skel[nearest] - moved)

    out: list[np.ndarray] = []
    for s in np.split(snapped, splits):
        if len(s) >= 5:
            inner = 0.25 * s[:-2] + 0.5 * s[1:-1] + 0.25 * s[2:]
            s = np.vstack([s[:1], inner, s[-1:]])
        out.append(s)

    final = np.vstack(out)
    back = np.sqrt(_pairwise_d2(sub, final).min(1))
    ahead = np.sqrt(_pairwise_d2(final, skel).min(1))
    residual = 0.5 * (float(ahead.mean()) + float(back.mean()))
    return [s * skel_scale + skel_origin for s in out], residual
