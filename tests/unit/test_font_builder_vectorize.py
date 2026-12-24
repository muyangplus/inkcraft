"""Scan bitmap -> ordered single-line strokes, and the hwbuilder command line."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from hwbuilder.__main__ import main as hwbuilder_main
from hwbuilder.priors import load_makemeahanzi_priors
from hwbuilder.skel_morph import chamfer_distance_transform, prune_skeleton_spurs, zhang_suen_thin
from hwbuilder.skel_resample import normalize_strokes_to_1000, rdp_simplify, resample_stroke
from hwbuilder.skel_tps import apply_tps, fit_tps
from hwbuilder.skeleton_align import VectorizeConfig, vectorize_glyph
from hwfont_sdk import HwFontReader


def _ink(*boxes: tuple[int, int, int, int], size: int = 80) -> np.ndarray:
    """White page with black rectangles given as (x0, y0, x1, y1)."""
    img = np.full((size, size), 255, dtype=np.uint8)
    for x0, y0, x1, y1 in boxes:
        img[y0:y1, x0:x1] = 0
    return img


def test_thinning_reduces_bar_to_one_pixel_line() -> None:
    skel = zhang_suen_thin(_ink((10, 30, 70, 37)) < 128)
    cols = skel[:, 20:60]
    assert (cols.sum(axis=0) == 1).all()
    assert set(np.nonzero(cols)[0].tolist()) <= {32, 33, 34}


def test_distance_transform_peaks_at_stroke_centre() -> None:
    dist = chamfer_distance_transform(_ink((10, 30, 70, 37)) < 128)
    assert int(np.argmax(dist[:, 40])) == 33 and dist[33, 40] == pytest.approx(4.0)
    assert dist[0, 0] == 0.0


def test_spur_pruning_keeps_main_stroke() -> None:
    skel = np.zeros((40, 40), dtype=bool)
    skel[20, 5:35] = True
    skel[17:20, 20] = True  # 3 px spur
    pruned = prune_skeleton_spurs(skel, max_spur_len_px=5.0)
    assert not pruned[17:19, 20].any()
    assert pruned[20, 5] and pruned[20, 34]
    assert prune_skeleton_spurs(skel, max_spur_len_px=1.0)[17, 20]


def test_rdp_and_resample_limits() -> None:
    line = np.column_stack([np.linspace(0, 300, 31), np.zeros(31)])
    assert rdp_simplify(line, 1.0).tolist() == [[0, 0], [300, 0]]
    corner = np.array([[0, 0], [100, 0], [100, 100]])
    assert len(rdp_simplify(corner, 1.0)) == 3

    dense = resample_stroke(np.array([[0, 0], [300, 0]]), max_dist=50)
    steps = np.linalg.norm(np.diff(dense, axis=0), axis=1)
    assert steps.max() <= 50.0 + 1e-9 and dense[-1].tolist() == [300, 0]
    assert len(resample_stroke(np.array([[0, 0], [9000, 0]]), max_points=20)) == 20


def test_normalize_preserves_aspect_ratio_inside_target_box() -> None:
    cfg = VectorizeConfig()
    out = normalize_strokes_to_1000([np.array([[0, 0], [40, 0]]), np.array([[20, 0], [20, 20]])], cfg)
    pts = np.vstack(out)
    assert pts.min(axis=0).tolist() == [60, 280] and pts.max(axis=0).tolist() == [940, 720]
    assert normalize_strokes_to_1000([], cfg) == []


def test_tps_reproduces_affine_motion() -> None:
    src = np.array([[0, 0], [1, 0], [0, 1], [1, 1], [0.5, 0.4]])
    ctrl, weights = fit_tps(src, src * 2.0 + [3.0, -1.0])
    query = np.array([[0.25, 0.75], [0.9, 0.1]])
    np.testing.assert_allclose(apply_tps(query, ctrl, weights), query * 2.0 + [3.0, -1.0], atol=1e-6)


def test_vectorize_with_template_follows_stroke_order() -> None:
    cross = _ink((10, 36, 70, 42), (37, 10, 43, 70))
    template = [np.array([[100, 480], [900, 480]]), np.array([[500, 100], [500, 900]])]
    res = vectorize_glyph(cross, "十", template_strokes=template)
    assert res.method == "tps_template" and len(res.strokes) == 2
    horizontal, vertical = (s.astype(int) for s in res.strokes)
    assert horizontal[-1, 0] - horizontal[0, 0] > 700  # left -> right, written first
    assert vertical[-1, 1] - vertical[0, 1] > 700  # top -> bottom
    assert all(s.min() >= 0 and s.max() <= 1000 for s in res.strokes)


def test_vectorize_without_template_traces_skeleton() -> None:
    bars = _ink((10, 60, 70, 66), (10, 14, 70, 20))
    res = vectorize_glyph(bars, "\ue000")  # private-use char: no built-in prior
    assert res.method == "heuristic_trace" and len(res.strokes) == 2
    top, bottom = res.strokes
    assert top[:, 1].max() < bottom[:, 1].min()  # upper stroke first
    assert top[0, 0] < top[-1, 0]


def test_vectorize_blank_cell() -> None:
    res = vectorize_glyph(_ink(), "空")
    assert res.method == "empty" and res.strokes == [] and res.warnings == ["empty_bitmap"]


def test_makemeahanzi_priors_flip_y_axis(tmp_path: Path) -> None:
    path = tmp_path / "graphics.txt"
    rows = [{"character": "一", "medians": [[[0, 900], [1024, 388]], [[5, 5]]]}, {"character": "空", "medians": []}]
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n\n", encoding="utf-8")
    priors = load_makemeahanzi_priors(path)
    assert list(priors) == ["一"] and len(priors["一"]) == 1
    np.testing.assert_allclose(priors["一"][0], [[0, 0], [1000, 500]])


def test_cli_sheets_then_build(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The two commands documented in docs/font_building.md, on a two-character sheet."""
    sheets = tmp_path / "sheets"
    args = ["sheets", "--preset", "custom", "--custom-chars", "永和 永", "--writer", "zhangsan", "--no-previews"]
    assert hwbuilder_main([*args, "--out", str(sheets)]) == 0
    info = json.loads(capsys.readouterr().out)
    assert (info["pages"], info["chars"]) == (1, 2)
    assert Path(info["pdf"]).read_bytes().startswith(b"%PDF") and Path(info["manifest"]).is_file()

    out = tmp_path / "zhangsan.hwfont"
    args = ["build", "--writer-name", "张三", "--style-tags", "行楷，自建", "--engine", "local_cpu"]
    args += ["--manifest", str(sheets / "manifest.json"), "--demo-synthetic", "--preset", "scanned_only"]
    assert hwbuilder_main([*args, "--variants", "2", "--out", str(out)]) == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["ok"] and summary["glyph_count"] == 2
    with HwFontReader(out) as reader:
        assert reader.verify().ok
        assert reader.meta.writer_name == "张三" and reader.meta.style_tags[:2] == ["行楷", "自建"]
        assert reader.charset() == {"永", "和"}
