"""Writer style model trained on this machine from the writer's own scans (NumPy only).

Every scanned glyph that has a stroke-order template gives point pairs `(template, handwriting)`,
because TPS alignment keeps the template's stroke order and count. The model learns the displacement
between the two as a function of where a point sits in the glyph and which kind of stroke it belongs
to, then applies it to templates of characters the writer never wrote.

It is a ridge regression on random Fourier features, so a few hundred glyphs train in seconds on a
CPU. Errors are measured on glyphs left out of training (cross-validation by glyph).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Sequence

import numpy as np

from hwbuilder.blas_threads import single_blas_thread
from hwbuilder.skel_tps import _normalize_point_set, sample_polyline_fixed

POINTS_PER_STROKE = 16
MIN_TRAINING_GLYPHS = 20
_N_FOURIER = 384
_N_FOLDS = 5
_RIDGE_CHOICES = (1.0, 10.0, 100.0, 1000.0)
_LENGTH_SCALE_CHOICES = (3.0, 6.0)

Strokes = Sequence[np.ndarray]


@dataclass
class StyleTrainingReport:
    """How well the model predicts handwriting it has not seen, in `0..1000` glyph units."""

    glyph_count: int
    template_error_u: float = 0.0
    model_error_u: float = 0.0
    applied: bool = False

    @property
    def improvement_pct(self) -> float:
        if self.template_error_u <= 0.0:
            return 0.0
        return round(100.0 * (1.0 - self.model_error_u / self.template_error_u), 1)

    def to_dict(self) -> dict[str, Any]:
        return {**asdict(self), "improvement_pct": self.improvement_pct}


def _valid(strokes: Strokes) -> list[np.ndarray]:
    return [np.asarray(s, dtype=np.float64) for s in strokes if len(s) >= 2]


def _unit_box(strokes: Strokes) -> tuple[np.ndarray, np.ndarray, float]:
    """Resample strokes to `(S, P, 2)` in the glyph's own unit box, plus the box origin and scale."""
    arrs = _valid(strokes)
    _, origin, scale = _normalize_point_set(np.vstack(arrs))
    pts = np.stack([sample_polyline_fixed(s, POINTS_PER_STROKE) for s in arrs])
    return (pts - origin) / scale, origin, scale


def _point_features(unit: np.ndarray) -> np.ndarray:
    """Describe each template point: place in the glyph, place in the stroke, and stroke shape."""
    n_strokes, n_pts, _ = unit.shape
    t = np.broadcast_to(np.linspace(0.0, 1.0, n_pts), (n_strokes, n_pts))
    tangent = np.gradient(unit, axis=1)
    tangent = tangent / np.maximum(np.linalg.norm(tangent, axis=2, keepdims=True), 1e-6)
    chord = unit[:, -1] - unit[:, 0]
    middle = unit[:, n_pts // 2] - 0.5 * (unit[:, 0] + unit[:, -1])
    length = np.linalg.norm(np.diff(unit, axis=1), axis=2).sum(axis=1, keepdims=True)
    order = np.linspace(0.0, 1.0, n_strokes)[:, None] if n_strokes > 1 else np.zeros((1, 1))
    crowd = np.full((n_strokes, 1), np.log1p(n_strokes))
    per_stroke = np.hstack([chord, middle, length, unit.mean(axis=1), order, crowd])
    per_stroke = np.repeat(per_stroke[:, None, :], n_pts, axis=1)
    # Ends of a stroke carry most of the personal habits, so give the model a curved view of t
    ends = np.stack([t, np.cos(np.pi * t), np.cos(2.0 * np.pi * t)], axis=2)
    return np.concatenate([unit, tangent, ends, per_stroke], axis=2).reshape(n_strokes * n_pts, -1)


class WriterStyleModel:
    """Displacement field from standard strokes to one writer's strokes."""

    def __init__(self, seed: int = 2026) -> None:
        self._seed = seed
        self._mean = np.zeros(0)
        self._std = np.ones(0)
        self._freq = np.zeros((0, 0))
        self._phase = np.zeros(0)
        self._weights = np.zeros((0, 2))
        self.report = StyleTrainingReport(glyph_count=0)

    def _set_basis(self, x: np.ndarray, length_scale: float) -> None:
        rng = np.random.default_rng(self._seed)
        self._mean = x.mean(axis=0)
        self._std = np.maximum(x.std(axis=0), 1e-6)
        self._freq = rng.normal(0.0, 1.0 / length_scale, size=(x.shape[1], _N_FOURIER))
        self._phase = rng.uniform(0.0, 2.0 * np.pi, size=_N_FOURIER)

    def _design(self, x: np.ndarray) -> np.ndarray:
        z = (x - self._mean) / self._std
        waves = np.sqrt(2.0 / _N_FOURIER) * np.cos(z @ self._freq + self._phase)
        return np.hstack([np.ones((len(z), 1)), z, waves * np.sqrt(z.shape[1])])

    @staticmethod
    def _solve(gram: np.ndarray, moment: np.ndarray, ridge: float) -> np.ndarray:
        penalty = ridge * np.eye(len(gram))
        penalty[0, 0] = 1e-6
        return np.linalg.solve(gram + penalty, moment)

    @single_blas_thread()
    def fit(self, pairs: Sequence[tuple[Strokes, Strokes]]) -> StyleTrainingReport:
        """Train on `(template_strokes, handwriting_strokes)` and measure the held-out error."""
        feats: list[np.ndarray] = []
        targets: list[np.ndarray] = []
        for template, written in pairs:
            tpl, own = _valid(template), _valid(written)
            if not tpl or len(tpl) != len(own):
                continue
            tpl_unit, _, _ = _unit_box(tpl)
            own_unit, _, _ = _unit_box(own)
            feats.append(_point_features(tpl_unit))
            targets.append((own_unit - tpl_unit).reshape(-1, 2))

        self.report = StyleTrainingReport(glyph_count=len(feats))
        if len(feats) < MIN_TRAINING_GLYPHS:
            return self.report

        x, y = np.vstack(feats), np.vstack(targets)
        sizes = [len(f) for f in feats]
        fold_of_glyph = np.random.default_rng(self._seed).permutation(len(feats)) % _N_FOLDS
        fold = np.repeat(fold_of_glyph, sizes)

        best: tuple[float, float, float] | None = None
        for length_scale in _LENGTH_SCALE_CHOICES:
            self._set_basis(x, length_scale)
            design = self._design(x)
            grams = [design[fold == k].T @ design[fold == k] for k in range(_N_FOLDS)]
            moments = [design[fold == k].T @ y[fold == k] for k in range(_N_FOLDS)]
            gram, moment = sum(grams), sum(moments)
            for ridge in _RIDGE_CHOICES:
                total = 0.0
                for k in range(_N_FOLDS):
                    w = self._solve(gram - grams[k], moment - moments[k], ridge)
                    total += float(np.linalg.norm(design[fold == k] @ w - y[fold == k], axis=1).sum())
                err = total / len(y)
                if best is None or err < best[0]:
                    best = (err, length_scale, ridge)

        assert best is not None
        error, length_scale, ridge = best
        self._set_basis(x, length_scale)
        design = self._design(x)
        self._weights = self._solve(design.T @ design, design.T @ y, ridge)

        self.report.template_error_u = round(1000.0 * float(np.linalg.norm(y, axis=1).mean()), 1)
        self.report.model_error_u = round(1000.0 * error, 1)
        self.report.applied = self.report.model_error_u < self.report.template_error_u
        return self.report

    @single_blas_thread()
    def apply(self, template: Strokes) -> list[np.ndarray]:
        """Rewrite template strokes in the writer's style, keeping the template's size and place."""
        arrs = _valid(template)
        if not arrs or not self.report.applied:
            return arrs
        unit, origin, scale = _unit_box(arrs)
        moved = unit + (self._design(_point_features(unit)) @ self._weights).reshape(unit.shape)
        return [np.clip(s * scale + origin, 0.0, 1000.0) for s in moved]
