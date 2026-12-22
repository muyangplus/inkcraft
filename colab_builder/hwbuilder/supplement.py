"""Add hand-written glyphs that an existing `.hwfont` lacks, without rebuilding it.

`read_supplement_scans` turns the scanned sheet into checked variants for the missing characters, and
`merge_glyphs` writes a copy of the font that contains them. Glyphs already in the font are never
touched: the merge is verified row by row against the original.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict, dataclass, field, replace
from functools import lru_cache
from pathlib import Path
import shutil
import sqlite3
from typing import Any, Callable, Collection, Literal, Mapping, Sequence

import numpy as np

from hwbuilder.local_runner import variation_strength
from hwbuilder.model_sdt import LocalStyleTransferAugmentor
from hwbuilder.qc_export import OCR_MISS, OcrHook, QCConfig, VariantCandidate, qc_char_variants
from hwbuilder.segment import SegmentConfig, segment_scan
from hwbuilder.sheet_gen import SheetManifest, fitz
from hwbuilder.skeleton_align import load_builtin_priors, load_makemeahanzi_priors, vectorize_glyph
from hwfont_sdk import HwFontMeta, HwFontReader, HwFontWriter, classify_char

CharStatus = Literal["added", "exists", "blank", "not_scanned", "page_unreadable", "qc_failed", "ocr_failed"]
Strokes = list[np.ndarray]

# `vectorize_glyph` stretches every glyph to this extent, whatever its size on paper
_VECTORIZED_SPAN_U = 880.0
_MIN_DIVERSITY_U = 14.0


@dataclass
class CharReport:
    """What became of one character on the sheet."""

    char: str
    status: CharStatus
    variants: int = 0
    detail: str = ""
    replaced: bool = False  # took the place of an auto-generated character

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class SupplementResult:
    char_variants: dict[str, list[VariantCandidate]] = field(default_factory=dict)
    reports: list[CharReport] = field(default_factory=list)


@lru_cache(maxsize=512)
def printed_ink_box(char: str) -> tuple[float, float, float, float] | None:
    """Size and height above the baseline (y = 800) of a printed character's ink, in glyph units.

    Its left edge is always at 100: glyph advances are measured from the ink, so the blank half of a
    full-width comma would only add a gap.
    """
    if fitz is None or not fitz.Font("china-s").has_glyph(ord(char)):
        return None
    left, scale = 200.0, 0.25
    with fitz.open() as doc:
        page = doc.new_page(width=1600, height=1400)
        page.insert_text(fitz.Point(left, 800), char, fontsize=1000, fontname="china-s")
        pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), colorspace=fitz.csGRAY)
    ink = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.stride)[:, : pix.width] < 128
    ys, xs = np.nonzero(ink)
    if not len(ys):
        return None
    width = (xs.max() + 1 - xs.min()) / scale
    box = (100.0, ys.min() / scale, 100.0 + min(width, 850.0), (ys.max() + 1) / scale)
    return tuple(float(np.clip(v, 0.0, 1000.0)) for v in box)  # type: ignore[return-value]


def _hanzi_box(font: Path) -> tuple[float, float, float, float]:
    """The square that a typical hanzi of this font fills, so that new ones come out the same size."""
    with sqlite3.connect(f"{font.as_uri()}?mode=ro", uri=True) as conn:
        rows = conn.execute(
            """
            SELECT v.bbox_x0, v.bbox_y0, v.bbox_x1, v.bbox_y1
            FROM variants v JOIN glyphs g ON g.glyph_id = v.glyph_id
            WHERE g.category = 'cjk' LIMIT 4000
            """
        ).fetchall()
    conn.close()
    if len(rows) < 10:
        return (60.0, 60.0, 940.0, 940.0)
    boxes = np.asarray(rows, dtype=np.float64)
    half = float(np.median(np.maximum(boxes[:, 2] - boxes[:, 0], boxes[:, 3] - boxes[:, 1]))) / 2
    cx, cy = (np.median(boxes[:, i] + boxes[:, i + 2]) / 2 for i in (0, 1))
    return (cx - half, cy - half, cx + half, cy + half)


def _fit(strokes: Strokes, box: tuple[float, float, float, float]) -> Strokes:
    """Scale and centre strokes inside `box`, keeping their proportions."""
    pts = np.vstack(strokes).astype(np.float64)
    lo, hi = pts.min(axis=0), pts.max(axis=0)
    corner, far = np.asarray(box[:2]), np.asarray(box[2:])
    scale = float(np.min((far - corner) / np.maximum(hi - lo, 1e-6)))
    offset = (corner + far) / 2 - (lo + hi) / 2 * scale
    return [np.clip(np.asarray(s, dtype=np.float64) * scale + offset, 0.0, 1000.0) for s in strokes]


def _failure(reasons: Sequence[str]) -> str:
    keys = {r.split(":")[0] for r in reasons}
    if "stroke_count_out_of_range" in keys:
        return "笔画数与标准字相差太多，可能写错或连笔过多"
    if "too_many_points" in keys or "too_many_strokes" in keys:
        return "笔画过于零碎，可能有污渍或反复描画"
    if "degenerate_bbox_span" in keys:
        return "墨迹太小"
    return "没有提取到可用的笔画"


def read_supplement_scans(
    font: str | Path,
    manifest: SheetManifest,
    scans: Sequence[tuple[int, str | Path]],
    *,
    stroke_file: str | Path | None = None,
    ocr_fn: OcrHook | None = None,
    seed: int = 2026,
    progress: Callable[[str, float, str], None] | None = None,
) -> SupplementResult:
    """Segment, vectorize and check `(page index, image)` scans for the characters `font` lacks."""
    font = Path(font).resolve()
    emit = progress or (lambda _stage, _pct, _msg: None)
    with HwFontReader(font) as reader:
        auto_generated = reader.auto_generated()
        existing = reader.charset() - auto_generated  # handwriting may replace generated characters
        per_glyph = reader.meta.variant_count / max(1, reader.meta.glyph_count)
    target_variants = int(np.clip(round(per_glyph), 1, 8))
    wanted = list(dict.fromkeys(c.char for p in manifest.pages for c in p.cells))
    pages_of: dict[str, set[int]] = defaultdict(set)
    for page_spec in manifest.pages:
        for cell in page_spec.cells:
            pages_of[cell.char].add(page_spec.page_index)

    seg_cfg = SegmentConfig(target_dpi=220, grid_color=manifest.grid_color)
    crops = []
    unreadable: set[int] = set()
    for i, (page_index, scan) in enumerate(scans):
        emit("segment", 5.0 + 25.0 * i / len(scans), f"正在切分采集表第 {page_index + 1} 页…")
        try:
            page_crops, diag = segment_scan(scan, manifest, page_index=page_index, config=seg_cfg)
        except (OSError, ValueError):  # not an image
            unreadable.add(page_index)
            continue
        # Without the corner marks the cells are guesswork, and strokes could end up under wrong names
        if diag["align_method"] == "fallback_resize":
            unreadable.add(page_index)
            continue
        crops.extend(page_crops)
    read_pages = {c.page for c in crops}

    emit("align", 32.0, "正在恢复笔顺…")
    priors = load_builtin_priors()
    if stroke_file is not None and Path(stroke_file).is_file():
        priors.update(load_makemeahanzi_priors(stroke_file))
    hanzi_box = _hanzi_box(font)
    written: dict[str, list[VariantCandidate]] = defaultdict(list)
    smudged: set[str] = set()
    for i, crop in enumerate(crops):
        if crop.char in existing or not crop.kept:
            continue
        if "too_dense" in crop.flags:
            smudged.add(crop.char)
            continue
        emit("align", 32.0 + 28.0 * i / len(crops), f"正在恢复笔顺：{crop.char}")
        res = vectorize_glyph(crop.binary, char=crop.char, priors=priors)
        if not res.strokes:
            smudged.add(crop.char)
            continue
        # The size on paper is lost by now: hanzi follow the font, the rest follows print,
        # or a comma would come out as large as a hanzi
        box = hanzi_box if classify_char(crop.char) == "cjk" else printed_ink_box(crop.char)
        strokes = _fit(res.strokes, box) if box is not None else res.strokes
        written[crop.char].append(VariantCandidate(strokes=strokes, source="scan", quality=res.quality, weight=1.5))

    profile = LocalStyleTransferAugmentor().fit({ch: [c.strokes for c in cs] for ch, cs in written.items()})
    # The strokes already have the writer's slant and proportions, so only natural variation is added
    variation = LocalStyleTransferAugmentor(
        replace(profile, slant_deg=0.0, aspect_x=1.0, aspect_y=1.0, y_offset_u=0.0)
    )

    result = SupplementResult()
    for i, ch in enumerate(wanted):
        emit("qc", 60.0 + 30.0 * i / len(wanted), f"正在检查：{ch}")
        if ch in existing:
            result.reports.append(CharReport(ch, "exists"))
            continue
        if ch not in written:
            pages, page = pages_of[ch], min(pages_of[ch]) + 1
            if ch in smudged:
                result.reports.append(CharReport(ch, "qc_failed", detail="墨迹过多或无法辨认"))
            elif pages & read_pages:
                result.reports.append(CharReport(ch, "blank"))
            elif pages & unreadable:
                result.reports.append(
                    CharReport(ch, "page_unreadable", detail=f"第 {page} 页没有找到四角定位标记")
                )
            else:
                result.reports.append(CharReport(ch, "not_scanned", detail=f"缺少第 {page} 页的扫描件"))
            continue

        span = max(float(np.ptp(np.vstack(written[ch][0].strokes), axis=0).max()), 1.0)
        size = min(1.0, span / _VECTORIZED_SPAN_U)
        cfg = QCConfig(
            min_chamfer_diversity_u=_MIN_DIVERSITY_U * size,
            ocr_reject_on_miss=True,
            max_variants_per_char=target_variants,
        )
        check = dict(reference_stroke_count=len(priors[ch]) if ch in priors else None, ocr_fn=ocr_fn, config=cfg)
        # Only the writer's own strokes decide whether a character gets in
        accepted, reports = qc_char_variants(ch, written[ch], **check)
        if not accepted:
            reasons = [r for rep in reports for r in rep.reasons]
            if OCR_MISS in reasons:
                result.reports.append(CharReport(ch, "ocr_failed", detail="识字检查认不出这个字"))
            else:
                result.reports.append(CharReport(ch, "qc_failed", detail=_failure(reasons)))
            continue
        if len(accepted) < target_variants:
            base = accepted[0].strokes
            made = variation.synthesize_variants(
                ch,
                base,
                n_variants=target_variants - len(accepted) + 2,
                seed=seed,
                diversity_boost=variation_strength(base) * size,
            )
            accepted, _ = qc_char_variants(
                ch,
                [VariantCandidate(strokes=s, source="generated", quality=0.92) for s in made],
                already_accepted=accepted,
                **check,
            )
        result.char_variants[ch] = accepted
        result.reports.append(
            CharReport(ch, "added", variants=len(accepted), replaced=ch in auto_generated)
        )
    return result


def _changed_rows(before: Path, after: Path, replaced: Collection[str] = ()) -> list[str]:
    """Tables of `after` in which a row of `before` is missing or different.

    Characters in `replaced` may change, except for the variants adjusted by hand.
    """
    codepoints = ",".join(str(ord(ch)) for ch in replaced)
    glyph_ids = f"(SELECT glyph_id FROM old.glyphs WHERE codepoint IN ({codepoints}))"
    free = f"(SELECT variant_id FROM old.variants WHERE glyph_id IN {glyph_ids} AND source <> 'manual')"
    skip = {
        "glyphs": f"WHERE glyph_id NOT IN {glyph_ids}",
        "variants": f"WHERE variant_id NOT IN {free}",
        "variant_assets": f"WHERE variant_id NOT IN {free}",
    }
    conn = sqlite3.connect(f"{after.as_uri()}?mode=ro", uri=True)
    try:
        conn.execute("ATTACH DATABASE ? AS old", (f"{before.as_uri()}?mode=ro",))
        return [
            table
            for table in ("glyphs", "variants", "kerning", "variant_assets")
            if conn.execute(
                f"SELECT EXISTS (SELECT * FROM old.{table} {skip.get(table, '')} "  # noqa: S608
                f"EXCEPT SELECT * FROM main.{table})"
            ).fetchone()[0]
        ]
    finally:
        conn.close()


def merge_glyphs(
    font: str | Path,
    out: str | Path,
    char_variants: Mapping[str, Sequence[VariantCandidate]],
    *,
    meta_changes: Mapping[str, Any] | None = None,
    auto_generated: bool = False,
) -> HwFontMeta:
    """Write `out`: a copy of `font` plus new characters. `font` itself is only read.

    Handwriting takes the place of auto-generated characters; `auto_generated` marks the new
    characters as such, and those never replace anything.
    """
    base, dest = Path(font).resolve(), Path(out).resolve()
    with HwFontReader(base) as reader:
        meta = reader.meta.model_copy(update=dict(meta_changes or {}))
        replaced = set() if auto_generated else reader.auto_generated() & set(char_variants)
        overlap = (reader.charset() - replaced) & set(char_variants)
    if overlap:
        raise ValueError(f"字库里已有这些字，不能覆盖：{''.join(sorted(overlap))}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(base, dest)
    try:
        writer = HwFontWriter.append_to(dest, meta)
        try:
            for ch, variants in char_variants.items():
                if ch in replaced:
                    writer.drop_auto_generated(ch)
                for v in variants:
                    writer.add_variant(
                        ch, v.strokes, source=v.source, quality=v.quality, weight=v.weight, advance=v.advance
                    )
                if auto_generated:
                    writer.mark_auto_generated(ch)
            writer.finalize()
        finally:
            writer.close()
        with HwFontReader(dest) as reader:
            report = reader.verify()
            merged = reader.meta
        if not report.ok:
            raise RuntimeError(f"补写后的字库校验失败：{'; '.join(report.errors)}")
        if changed := _changed_rows(base, dest, replaced):
            raise RuntimeError(f"补写后原有内容发生变化，已放弃：{'、'.join(changed)}")
        return merged
    except BaseException:
        dest.unlink(missing_ok=True)
        raise
