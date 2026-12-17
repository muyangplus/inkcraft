"""Unit tests for writing-area-driven automatic layout parameters (`lines_per_page`, `chars_per_line`, `auto_font_size`)."""

from __future__ import annotations

from pathlib import Path

import pytest

from hwfont_sdk.reader import HwFontReader
from inkcraft.api.schemas import (
    LayoutConfig,
    MarginsMM,
    PageRuleOverride,
    RuledConfig,
    WritingRegion,
)
from inkcraft.docparse.service import parse_plain_text
from inkcraft.layout.compose.rules import (
    compute_effective_line_pitch_mm,
    resolve_writing_area_typography,
)
from inkcraft.layout.composer import compose_document


def _load_reader() -> HwFontReader | None:
    p = Path(__file__).resolve().parents[2] / "fonts" / "xzj_3500.hwfont"
    return HwFontReader(p) if p.exists() else None


def _count_text_lines_by_y(page, expected_pitch_mm: float) -> int:
    """Count distinct horizontal text lines by clustering stroke vertical centers."""
    ys = sorted(
        0.5 * (min(st.pts[1::2]) + max(st.pts[1::2]))
        for st in page.strokes
        if st.kind == "text" and len(st.pts) >= 4
    )
    if not ys:
        return 0
    clusters = [ys[0]]
    thresh = expected_pitch_mm * 0.52
    for y in ys[1:]:
        if y - clusters[-1] > thresh:
            clusters.append(y)
    return len(clusters)


def test_resolve_writing_area_defaults_match_manual_pitch() -> None:
    res = resolve_writing_area_typography(
        area_w_mm=170.0,
        area_h_mm=253.0,
        font_size_mm=6.0,
        line_spacing=1.5,
        line_spacing_mm=None,
        char_spacing=0.05,
        ruled_style="none",
        ruled_pitch_mm=9.0,
    )
    assert res.font_size_mm == pytest.approx(6.0)
    assert res.line_pitch_mm == pytest.approx(compute_effective_line_pitch_mm(6.0, 1.5, None, 1.0))
    assert res.char_spacing == pytest.approx(0.05)
    assert not res.auto_line_pitch and not res.auto_font_size and not res.auto_char_spacing
    assert res.estimated_lines == 28


def test_resolve_lines_per_page_and_auto_font() -> None:
    res = resolve_writing_area_typography(
        area_w_mm=170.0,
        area_h_mm=220.0,
        font_size_mm=6.0,
        line_spacing=1.5,
        line_spacing_mm=None,
        char_spacing=0.05,
        lines_per_page=22,
        auto_font_size=True,
        auto_font_ratio=0.68,
    )
    assert res.auto_line_pitch is True
    assert res.auto_font_size is True
    assert res.line_pitch_mm == pytest.approx(10.0)
    assert res.line_spacing_mm == pytest.approx(10.0)
    assert res.font_size_mm == pytest.approx(6.8)
    assert res.estimated_lines == 22


def test_resolve_lines_and_chars_combined_constrains_font_and_spacing() -> None:
    res = resolve_writing_area_typography(
        area_w_mm=170.0,
        area_h_mm=220.0,
        font_size_mm=6.0,
        line_spacing=1.5,
        line_spacing_mm=None,
        char_spacing=0.05,
        ruled_style="grid",
        ruled_pitch_mm=9.0,
        lines_per_page=22,
        chars_per_line=25,
        auto_font_size=True,
        auto_font_ratio=0.68,
        cjk_advance_ratio=0.96,
    )
    assert res.line_pitch_mm == pytest.approx(10.0)
    assert res.ruled_pitch_mm == pytest.approx(10.0)
    assert res.grid_col_pitch_mm == pytest.approx((170.0 - 0.15) / 25.0, abs=1e-3)
    assert res.font_size_mm < 6.8  # horizontal width cell tighter than vertical 6.8mm
    assert res.estimated_lines == 22
    assert res.estimated_chars_per_line == 25


def test_compose_direct_writing_area_exact_lines_and_chars() -> None:
    reader = _load_reader()
    # 550 chars = 22 lines * 25 chars/line + 50 extra chars (2 lines on page 2)
    text = "测试自动排版行距字数" * 60  # 10 * 60 = 600 chars
    doc = parse_plain_text("", text, "doc_area_exact")
    cfg = LayoutConfig()
    # Direct 0-margin writing area (170 x 220 mm)
    cfg.page.size = "custom"
    cfg.page.width_mm = 170.0
    cfg.page.height_mm = 220.0
    cfg.page.margins_mm = MarginsMM(top=0.0, right=0.0, bottom=0.0, left=0.0)
    cfg.text.lines_per_page = 22
    cfg.text.chars_per_line = 25
    cfg.text.auto_font_size = True
    cfg.text.first_line_indent_chars = 0.0
    cfg.perturb.neatness = 1.0
    cfg.fallback.policy = "builtin_single_line"

    pages = compose_document(doc, reader, cfg)
    assert len(pages) == 2
    assert _count_text_lines_by_y(pages[0], 10.0) == 22
    assert _count_text_lines_by_y(pages[1], 10.0) == 2
    assert pages[0].bbox[0] >= 0.0 and pages[0].bbox[2] <= 170.5
    assert pages[0].bbox[1] >= 0.0 and pages[0].bbox[3] <= 220.5


def test_compose_ruled_lines_sync_with_lines_per_page() -> None:
    reader = _load_reader()
    doc = parse_plain_text("", "第一行测试内容\n\n第二行测试内容", "doc_ruled_auto")
    cfg = LayoutConfig()
    cfg.page.width_mm = 210.0
    cfg.page.height_mm = 297.0
    cfg.page.margins_mm = MarginsMM(top=47.0, right=20.0, bottom=50.0, left=20.0)  # area_h = 200mm
    cfg.text.lines_per_page = 16  # pitch = 12.5mm
    cfg.text.auto_font_size = True
    cfg.text.ruled = RuledConfig(style="lines", pitch_mm=9.0, draw=True)
    cfg.fallback.policy = "builtin_single_line"

    pages = compose_document(doc, reader, cfg)
    assert len(pages) == 1
    rule_strokes = [s for s in pages[0].strokes if s.kind == "rule"]
    assert len(rule_strokes) == 16


def test_compose_per_page_rule_and_body_region_lines_per_page() -> None:
    reader = _load_reader()
    text = "实验报告书写区域自动行数测试内容" * 35  # 16 * 35 = 560 chars
    doc = parse_plain_text("", text, "doc_page_rules_auto")
    cfg = LayoutConfig()
    cfg.page.width_mm = 210.0
    cfg.page.height_mm = 297.0
    cfg.text.first_line_indent_chars = 0.0
    cfg.text.chars_per_line = 20
    cfg.text.auto_font_size = True
    cfg.perturb.neatness = 1.0
    cfg.fallback.policy = "builtin_single_line"
    cfg.page_rules.strategy = "first_and_rest"
    cfg.page_rules.first_page = PageRuleOverride(
        label="首页",
        margins_mm=MarginsMM(top=97.0, right=20.0, bottom=20.0, left=20.0),  # h = 180mm
        lines_per_page=12,  # 15mm pitch -> 12 * 20 = 240 chars on page 1
    )
    cfg.page_rules.rest_pages = PageRuleOverride(
        label="续页",
        margins_mm=MarginsMM(top=22.0, right=20.0, bottom=25.0, left=20.0),  # h = 250mm
        lines_per_page=20,  # 12.5mm pitch -> up to 400 chars on page 2
    )

    pages = compose_document(doc, reader, cfg)
    assert len(pages) == 2
    assert _count_text_lines_by_y(pages[0], 15.0) == 12
    assert _count_text_lines_by_y(pages[1], 12.5) == 16  # 320 / 20 = 16 lines

    # Multi-line field region with explicit lines_per_page & chars_per_line
    cfg_reg = LayoutConfig()
    cfg_reg.fallback.policy = "builtin_single_line"
    cfg_reg.regions = [
        WritingRegion(
            region_id="reg_notes",
            name="备注栏",
            role="field",
            text="一二三四五六七八九十一二三四五六七八九十一二三四五六七八九十",
            page_scope="1",
            x_mm=20.0,
            y_mm=30.0,
            width_mm=100.0,
            height_mm=40.0,
            single_line=False,
            auto_fit=False,
            lines_per_page=4,
            chars_per_line=10,
            auto_font_size=True,
            valign="top",
        )
    ]
    reg_pages = compose_document(parse_plain_text("", "", "doc_reg_only"), reader, cfg_reg)
    assert len(reg_pages) == 1
    assert _count_text_lines_by_y(reg_pages[0], 10.0) == 3  # 30 chars / 10 chars/line = 3 lines
    assert reg_pages[0].bbox[0] >= 19.0 and reg_pages[0].bbox[2] <= 121.0
    assert reg_pages[0].bbox[1] >= 29.0 and reg_pages[0].bbox[3] <= 71.0
