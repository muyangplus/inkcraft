"""Make characters a font lacks from the handwriting it already has: no sheet, no scan.

The hanzi of the font are paired with their standard strokes and train the same `WriterStyleModel` a
full build uses. Whether that learned anything is measured on characters left out of training; if
not, the new characters are plain standard strokes with natural variation, and the caller is told.

Characters made here are marked in the font (see `AUTO_GENERATED_NOTE`) and never used for training.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any, Callable, Literal, Mapping, Sequence

import numpy as np

from hwbuilder.local_runner import variation_strength
from hwbuilder.model_sdt import LocalStyleTransferAugmentor
from hwbuilder.qc_export import OCR_MISS, OcrHook, QCConfig, VariantCandidate, qc_char_variants
from hwbuilder.skel_tps import sample_polyline_fixed
from hwbuilder.priors import parse_makemeahanzi_line
from hwbuilder.skeleton_align import load_builtin_priors, load_makemeahanzi_priors
from hwbuilder.style_model import MIN_TRAINING_GLYPHS, StyleTrainingReport, WriterStyleModel
from hwbuilder.supplement import _MIN_DIVERSITY_U, _VECTORIZED_SPAN_U, Strokes, _failure
from hwfont_sdk import HwFontReader, classify_char

Basis = Literal["handwriting", "font", "none"]
FillStatus = Literal["generated", "exists", "no_template", "not_hanzi", "qc_failed", "ocr_failed"]

_MIN_SIZE_SAMPLES = 10
# Pairs whose strokes are written in another order would teach the model nonsense
_MIN_MATCHING_STROKES = 0.8


@dataclass
class FillTraining:
    """What the new characters are based on, for the user to judge."""

    basis: Basis  # "handwriting": scanned or hand-edited glyphs; "font": any other glyph of the font
    learned: bool
    usable_chars: int
    minimum: int = MIN_TRAINING_GLYPHS
    report: StyleTrainingReport = field(default_factory=lambda: StyleTrainingReport(glyph_count=0))

    def to_dict(self) -> dict[str, Any]:
        return {
            "basis": self.basis,
            "learned": self.learned,
            "usable_chars": self.usable_chars,
            "minimum": self.minimum,
            "template_error_u": self.report.template_error_u,
            "model_error_u": self.report.model_error_u,
            "improvement_pct": self.report.improvement_pct,
        }


@dataclass
class FillReport:
    char: str
    status: FillStatus
    variants: int = 0
    detail: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class FillResult:
    training: FillTraining
    char_variants: dict[str, list[VariantCandidate]] = field(default_factory=dict)
    reports: list[FillReport] = field(default_factory=list)
    examples: list[str] = field(default_factory=list)  # characters of the font to compare with


def load_templates(stroke_file: str | Path | None) -> dict[str, Strokes]:
    """Standard strokes by character."""
    priors = load_builtin_priors()
    if stroke_file is not None and Path(stroke_file).is_file():
        priors.update(load_makemeahanzi_priors(stroke_file))
    return priors


def find_template(ch: str, stroke_file: str | Path | None) -> Strokes | None:
    """Standard strokes of one character, without parsing the whole file."""
    if stroke_file is not None and Path(stroke_file).is_file():
        with Path(stroke_file).open(encoding="utf-8") as fh:
            line = next((line for line in fh if line.startswith(f'{{"character":"{ch}"')), None)
        if line is not None and (parsed := parse_makemeahanzi_line(line)) is not None:
            return parsed[1]
    return load_builtin_priors().get(ch)


def _is_hanzi(ch: str) -> bool:
    return classify_char(ch) == "cjk"


def _same_order(template: Strokes, written: Strokes) -> bool:
    """Whether most strokes lie closest to the template stroke with the same number and direction."""

    def unit(strokes: Strokes) -> np.ndarray:
        pts = np.stack([sample_polyline_fixed(np.asarray(s, dtype=np.float64), 8) for s in strokes])
        lo, hi = pts.min(axis=(0, 1)), pts.max(axis=(0, 1))
        return (pts - lo) / np.maximum(hi - lo, 1.0)

    a, b = unit(written), unit(template)
    dist = np.linalg.norm(a[:, None] - b[None], axis=3).mean(axis=2)
    own = np.diag(dist)
    other = dist + np.where(np.eye(len(a), dtype=bool), np.inf, 0.0)
    backwards = np.linalg.norm(a[:, ::-1] - b, axis=2).mean(axis=1)
    good = (own <= other.min(axis=1, initial=np.inf)) & (own <= backwards)
    return float(good.mean()) >= _MIN_MATCHING_STROKES


def _bounds(strokes: Strokes) -> np.ndarray:
    pts = np.vstack(strokes)
    return np.concatenate([pts.min(axis=0), pts.max(axis=0)]).astype(np.float64)


class _Placement:
    """Where and how large this font draws a character, given its standard strokes.

    Some fonts stretch every hanzi to one size, others keep 口 smaller than 国; a line fitted to the
    glyphs the font has covers both.
    """

    def __init__(self, pairs: Sequence[tuple[np.ndarray, np.ndarray]]) -> None:
        tpl = np.array([self._describe(a) for a, _ in pairs]).reshape(-1, 3)
        own = np.array([self._describe(b) for _, b in pairs]).reshape(-1, 3)
        self._lines: list[tuple[float, float]] = []
        for i in range(3):
            x, y = tpl[:, i], own[:, i]
            if len(x) < _MIN_SIZE_SAMPLES:
                self._lines.append((1.0, 0.0))
                continue
            spread = float(((x - x.mean()) ** 2).sum())
            slope = float(((x - x.mean()) * (y - y.mean())).sum()) / spread if spread > 1e-6 else 0.0
            slope = float(np.clip(slope, 0.0, 1.2))
            self._lines.append((slope, float(np.median(y - slope * x))))

    @staticmethod
    def _describe(box: np.ndarray) -> tuple[float, float, float]:
        x0, y0, x1, y1 = box
        return max(x1 - x0, y1 - y0), (x0 + x1) / 2, (y0 + y1) / 2

    def place(self, strokes: Strokes, template: Strokes) -> Strokes:
        span, cx, cy = (a * v + b for (a, b), v in zip(self._lines, self._describe(_bounds(template))))
        now, nx, ny = self._describe(_bounds(strokes))
        scale = float(np.clip(span, 40.0, 1000.0)) / max(now, 1.0)
        # Shift rather than cut off what would stick out of the glyph's square
        half = (_bounds(strokes)[2:] - _bounds(strokes)[:2]) * scale / 2
        centre = np.clip(np.array([cx, cy]), np.minimum(half, 500.0), np.maximum(1000.0 - half, 500.0))
        return [np.clip((s - (nx, ny)) * scale + centre, 0.0, 1000.0) for s in strokes]


def _collect(
    font: Path, templates: Mapping[str, Strokes]
) -> tuple[Basis, list[tuple[str, Strokes]], _Placement, int, set[str]]:
    """Training glyphs (one per character), how the font sizes its hanzi, and what it contains."""
    by_hand: list[tuple[str, Strokes]] = []
    any_source: list[tuple[str, Strokes]] = []
    boxes: list[tuple[np.ndarray, np.ndarray]] = []
    with HwFontReader(font) as reader:
        per_glyph = reader.meta.variant_count / max(1, reader.meta.glyph_count)
        auto, charset = reader.auto_generated(), set(reader.charset())
        for ch in sorted(charset - auto):
            template = templates.get(ch)
            if template is None or not _is_hanzi(ch):
                continue
            variants = reader.variants(ch)
            hand = [v for v in variants if v.source in ("scan", "manual")]
            for v in (hand or variants)[:1]:
                boxes.append((_bounds(template), np.asarray(v.bbox, dtype=np.float64)))
            for pool, found in ((by_hand, hand), (any_source, variants)):
                # One glyph per character, or the held-out ones would have a twin in training
                for v in sorted(found, key=lambda v: -v.quality):
                    strokes = [s.pts.astype(np.float64) for s in v.strokes]
                    if len(strokes) == len(template) and _same_order(template, strokes):
                        pool.append((ch, strokes))
                        break
    target_variants = int(np.clip(round(per_glyph), 1, 8))
    placement = _Placement(boxes)
    if len(by_hand) >= MIN_TRAINING_GLYPHS:
        return "handwriting", by_hand, placement, target_variants, charset
    if len(any_source) >= MIN_TRAINING_GLYPHS:
        return "font", any_source, placement, target_variants, charset
    return "none", any_source, placement, target_variants, charset


def fill_missing(
    font: str | Path,
    chars: Sequence[str],
    *,
    stroke_file: str | Path | None = None,
    ocr_fn: OcrHook | None = None,
    seed: int = 2026,
    progress: Callable[[str, float, str], None] | None = None,
) -> FillResult:
    """Make checked variants for those of `chars` that `font` lacks. The font is only read."""
    font = Path(font).resolve()
    emit = progress or (lambda _stage, _pct, _msg: None)
    emit("align", 3.0, "正在载入标准笔顺…")
    templates = load_templates(stroke_file)
    emit("align", 12.0, "正在读取字库里的笔迹…")
    basis, samples, placement, target_variants, charset = _collect(font, templates)

    emit("train", 18.0, f"正在用 {len(samples)} 个字学习笔迹…")
    model = WriterStyleModel(seed=seed)
    report = model.fit([(templates[ch], strokes) for ch, strokes in samples])
    training = FillTraining(basis=basis, learned=report.applied, usable_chars=len(samples), report=report)
    profile = LocalStyleTransferAugmentor().fit({ch: [strokes] for ch, strokes in samples})
    # Slant and proportions come from the model, or not at all; this only adds natural variation
    variation = LocalStyleTransferAugmentor(
        replace(profile, slant_deg=0.0, aspect_x=1.0, aspect_y=1.0, y_offset_u=0.0)
    )

    result = FillResult(training=training, examples=[ch for ch, _ in samples])
    wanted = list(dict.fromkeys(chars))
    for i, ch in enumerate(wanted):
        if i % 10 == 0:
            emit("synthesize", 25.0 + 73.0 * i / len(wanted), f"正在生成并检查（{i}/{len(wanted)}）…")
        if ch in charset:
            result.reports.append(FillReport(ch, "exists"))
            continue
        if not _is_hanzi(ch):
            result.reports.append(FillReport(ch, "not_hanzi"))
            continue
        template = templates.get(ch)
        if template is None:
            result.reports.append(FillReport(ch, "no_template"))
            continue

        base = placement.place(model.apply(template), template)
        size = min(1.0, max(float(np.ptp(np.vstack(base), axis=0).max()), 1.0) / _VECTORIZED_SPAN_U)
        cfg = QCConfig(
            min_chamfer_diversity_u=_MIN_DIVERSITY_U * size,
            ocr_reject_on_miss=True,
            max_variants_per_char=target_variants,
        )
        accepted: list[VariantCandidate] = []
        reasons: list[str] = []
        for attempt in range(2):
            made = variation.synthesize_variants(
                ch,
                base,
                n_variants=target_variants - len(accepted) + 2,
                seed=seed + attempt,
                diversity_boost=variation_strength(base) * size,
            )
            # What the model predicts is closest to the handwriting, so it comes first as it is
            candidates = [base, *made] if training.learned and not attempt else made
            accepted, checks = qc_char_variants(
                ch,
                [VariantCandidate(strokes=s, source="generated", quality=0.92) for s in candidates],
                reference_stroke_count=len(template),
                ocr_fn=ocr_fn,
                config=cfg,
                already_accepted=accepted,
            )
            reasons.extend(r for c in checks for r in c.reasons)
            if len(accepted) >= target_variants:
                break
        if accepted:
            result.char_variants[ch] = accepted
            result.reports.append(FillReport(ch, "generated", variants=len(accepted)))
        elif OCR_MISS in reasons:
            result.reports.append(FillReport(ch, "ocr_failed", detail="识字检查认不出生成的字"))
        else:
            result.reports.append(FillReport(ch, "qc_failed", detail=_failure(reasons)))
    return result
