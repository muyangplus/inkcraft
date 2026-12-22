"""Page geometry, page scopes, per-page rules, and mixed-writer pooling."""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pytest

from inkcraft.api.schemas import LayoutConfig, PageRuleOverride, WritingRegion
from inkcraft.layout.compose.rules import (
    build_block_box_label,
    diff_counts,
    make_selector_pool,
    matches_page_scope,
    max_explicit_region_page,
    merge_counts,
    resolve_page_rule,
    resolve_page_size,
)
from inkcraft.writers.selector import MixedVariantSelector


@pytest.mark.parametrize(
    ("scope", "pages"),
    [
        ("all", {1, 2, 3, 4, 5, 6}),
        ("", {1, 2, 3, 4, 5, 6}),
        ("first", {1}),
        ("rest", {2, 3, 4, 5, 6}),
        ("odd", {1, 3, 5}),
        ("even", {2, 4, 6}),
        ("3", {3}),
        ("2-4", {2, 3, 4}),
        ("5+", {5, 6}),
        ("1, 3-4 ,6", {1, 3, 4, 6}),
        ("FIRST", {1}),
        ("bogus", set()),
        ("a-b", set()),
    ],
)
def test_matches_page_scope(scope: str, pages: set[int]) -> None:
    assert {p for p in range(1, 7) if matches_page_scope(scope, p - 1)} == pages


@pytest.mark.parametrize(
    ("page", "expected"),
    [
        ({"size": "A4"}, (210.0, 297.0)),
        ({"size": "A5", "width_mm": 148, "height_mm": 210}, (148.0, 210.0)),
        ({"size": "A4", "orientation": "landscape"}, (297.0, 210.0)),
        # Explicit dimensions win over a stale size name.
        ({"size": "A4", "width_mm": 120, "height_mm": 180}, (120.0, 180.0)),
        ({"size": "custom", "width_mm": 200, "height_mm": 100}, (100.0, 200.0)),
        ({"size": "custom", "width_mm": 200, "height_mm": 100, "orientation": "landscape"}, (200.0, 100.0)),
    ],
)
def test_resolve_page_size(page: dict, expected: tuple[float, float]) -> None:
    assert resolve_page_size(LayoutConfig.model_validate({"page": page})) == expected


def _region(scope: str, **kw) -> WritingRegion:
    return WritingRegion.model_validate({"region_id": "r1", "role": "field", "text": "张三", "page_scope": scope, **kw})


@pytest.mark.parametrize(("scope", "last"), [("1", 0), ("4", 3), ("2-5", 4), ("3+", 2), ("1,6", 5), ("all", 0)])
def test_max_explicit_region_page(scope: str, last: int) -> None:
    assert max_explicit_region_page([_region(scope)]) == last


def test_max_explicit_region_page_ignores_disabled_empty_and_body_regions() -> None:
    regions = [_region("7", enabled=False), _region("8", text="  "), _region("9", role="body")]
    assert max_explicit_region_page(regions) == 0


def _rules(strategy: str, **kw) -> LayoutConfig:
    return LayoutConfig.model_validate({"page_rules": {"strategy": strategy, **kw}})


def test_page_rule_strategies() -> None:
    ab = _rules("first_and_rest", first_page={"font_size_mm": 9}, rest_pages={"font_size_mm": 5})
    assert [resolve_page_rule(i, ab).font_size_mm for i in range(3)] == [9, 5, 5]
    # Unlabelled rules get a readable default label without mutating the config.
    assert resolve_page_rule(0, ab).label == "首页方案 A"
    assert ab.page_rules.first_page.label == ""

    oe = _rules("odd_even", odd_pages={"font_size_mm": 6}, even_pages={"font_size_mm": 7})
    assert [resolve_page_rule(i, oe).font_size_mm for i in range(4)] == [6, 7, 6, 7]

    uniform = _rules("uniform", uniform={"font_size_mm": 8})
    assert [resolve_page_rule(i, uniform).font_size_mm for i in (0, 9)] == [8, 8]


def test_custom_page_rules_prefer_exact_page_then_range_then_default() -> None:
    cfg = _rules(
        "custom",
        custom_pages={
            "2-4": {"font_size_mm": 4},
            "3": {"font_size_mm": 3, "label": "第三页"},
            "6+": {"font_size_mm": 6},
            "default": {"font_size_mm": 10},
        },
    )
    assert [resolve_page_rule(i, cfg).font_size_mm for i in range(7)] == [10, 4, 3, 4, 10, 6, 6]
    assert resolve_page_rule(2, cfg).label == "第三页"
    assert resolve_page_rule(1, cfg).label == "第 2-4 页方案"

    no_default = _rules("custom", custom_pages={"2": {}}, rest_pages={"font_size_mm": 5})
    assert resolve_page_rule(0, no_default).font_size_mm == 5
    assert isinstance(resolve_page_rule(1, no_default), PageRuleOverride)


def test_count_helpers() -> None:
    dst = {"永": 1}
    delta = diff_counts({"永": 2, "和": 1}, {"永": 5, "和": 1, "九": 2})
    assert delta == {"永": 3, "九": 2}
    merge_counts(dst, delta)
    assert dst == {"永": 4, "九": 2}


def test_block_box_label_truncates_and_falls_back_to_id() -> None:
    long = SimpleNamespace(type="paragraph", block_id="b1", plain_text=lambda: "一二三四五六七八九十" * 3)
    assert build_block_box_label(long) == "段落 · 一二三四五六七八九十一二三四五六七八…"
    empty = SimpleNamespace(type="chart", block_id="b2", asset_name=None, plain_text=lambda: "")
    assert build_block_box_label(empty) == "图表 · b2"


class _FakeReader:
    def __init__(self, writer_id: str) -> None:
        self.meta = SimpleNamespace(writer_id=writer_id, units_per_em=1000, baseline_y=800, default_advance=1000)

    def variants(self, _ch: str) -> list:
        return []

    def kerning(self, _left: str, _right: str) -> int:
        return 0


def test_selector_pool_resolves_overrides_and_mix() -> None:
    readers = {wid: _FakeReader(wid) for wid in ("a", "b")}
    plain = make_selector_pool(readers["a"], LayoutConfig(), readers.get)
    assert plain(None)[3] == "a"
    assert plain("b")[3] == "b"
    assert plain("missing")[3] == "a"  # unknown writer falls back to the default one
    assert plain("b")[0] is plain("b")[0]

    mix = [{"writer_id": "a", "weight": 1}, {"writer_id": "b", "weight": 2}]
    mixed = make_selector_pool(readers["a"], LayoutConfig.model_validate({"writer_mix": mix}), readers.get)
    assert isinstance(mixed(None)[0], MixedVariantSelector)
    assert not isinstance(mixed("b")[0], MixedVariantSelector)  # explicit writer bypasses the mix

    mix[1]["weight"] = 0
    single = make_selector_pool(readers["a"], LayoutConfig.model_validate({"writer_mix": mix}), readers.get)
    assert not isinstance(single(None)[0], MixedVariantSelector)
    assert single(None)[0].select("永", np.random.default_rng(0)).is_fallback
