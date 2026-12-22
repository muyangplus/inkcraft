"""Regressions: font upgrades, sparse Word charts, .env comments, bundle contents, LRU variants."""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path

import numpy as np
import pytest

from hwfont_sdk import HwFontMeta, HwFontWriter
from inkcraft.__main__ import _load_dotenv
from inkcraft.docparse.docx_chart import parse_drawingml_chart_xml
from inkcraft.writers.registry import WriterRegistry
from inkcraft.writers.selector import VariantSelector

ROOT = Path(__file__).resolve().parents[2]


def _font(path: Path, writer_id: str, alias: str = "", variants: int = 1) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    writer = HwFontWriter(path, HwFontMeta(writer_id=writer_id, writer_name="甲", writer_alias=alias))
    for i in range(variants):
        writer.add_variant("永", [np.array([[200, 200 + i * 30], [800, 200 + i * 30]])], source="scan")
    return Path(writer.finalize())


def test_importing_a_new_version_under_another_name_replaces_the_old_one(tmp_path: Path) -> None:
    fonts = tmp_path / "fonts"
    _font(fonts / "other.hwfont", "w-other")
    _font(fonts / "z_v1.hwfont", "w-1", "v1")
    reg = WriterRegistry(fonts)
    reg.set_active("w-other")
    reg.import_file(_font(tmp_path / "up.hwfont", "w-1", "v2"), "a_v2.hwfont")

    reader = reg.get("w-1")
    for _ in range(3):
        reg.rescan()
        assert reg.get("w-1") is reader
    assert reader is not None and reader.meta.writer_alias == "v2" and reader.variants("永")
    assert {p.name for p in fonts.glob("*.hwfont")} == {"other.hwfont", "a_v2.hwfont"}
    reg.close()


def test_duplicate_files_settle_on_the_newest_and_are_deleted_together(tmp_path: Path) -> None:
    fonts = tmp_path / "fonts"
    _font(fonts / "other.hwfont", "w-other")
    os.utime(_font(fonts / "a_new.hwfont", "w-1", "new"), (2000, 2000))
    os.utime(_font(fonts / "z_old.hwfont", "w-1", "old"), (1000, 1000))
    reg = WriterRegistry(fonts)
    reader = reg.get("w-1")
    reg.rescan()
    assert reader is not None and reg.get("w-1") is reader and reader.meta.writer_alias == "new"

    reg.set_active("w-other")
    reg.delete("w-1")
    reg.rescan()
    assert reg.get("w-1") is None
    assert [p.name for p in fonts.glob("*.hwfont")] == ["other.hwfont"]
    reg.close()


def _pts(points: dict[int, object]) -> str:
    return "".join(f'<c:pt idx="{i}"><c:v>{v}</c:v></c:pt>' for i, v in points.items())


def _chart(kind: str, series: str) -> bytes:
    return (
        '<c:chartSpace xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart">'
        f"<c:chart><c:plotArea><c:{kind}><c:ser>{series}</c:ser></c:{kind}></c:plotArea></c:chart></c:chartSpace>"
    ).encode()


def _num(tag: str, points: dict[int, object]) -> str:
    return f"<c:{tag}><c:numRef><c:numCache>{_pts(points)}</c:numCache></c:numRef></c:{tag}>"


def test_empty_chart_cells_keep_later_values_aligned() -> None:
    cats = f"<c:cat><c:strRef><c:strCache>{_pts({0: '甲', 1: '乙', 2: '丙'})}</c:strCache></c:strRef></c:cat>"
    chart = parse_drawingml_chart_xml(_chart("barChart", cats + _num("val", {0: 10, 2: 30})))
    assert chart is not None
    assert chart.categories == ["甲", "乙", "丙"]
    assert chart.series[0].values == [10.0, 0.0, 30.0]


def test_scatter_points_missing_a_coordinate_are_dropped() -> None:
    xml = _chart("scatterChart", _num("xVal", {0: 1, 1: 2, 2: 3}) + _num("yVal", {0: 10, 2: 30}))
    chart = parse_drawingml_chart_xml(xml)
    assert chart is not None
    assert chart.series[0].x_values == [1.0, 3.0]
    assert chart.series[0].values == [10.0, 30.0]


def test_forged_chart_index_does_not_allocate_a_huge_list() -> None:
    chart = parse_drawingml_chart_xml(_chart("barChart", _num("val", {0: 1, 2_000_000_000: 2})))
    assert chart is not None and chart.series[0].values == [1.0, 2.0]


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("8          # 显存上限", "8"),
        ('"a # b"  # 说明', "a # b"),
        ("'x'", "x"),
        ("C:/a#b/python.exe", "C:/a#b/python.exe"),
        ("  # 只有注释", ""),
    ],
)
def test_dotenv_inline_comments(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, raw: str, expected: str
) -> None:
    monkeypatch.setattr(os, "environ", dict(os.environ))
    env = tmp_path / ".env"
    env.write_text(f"INKCRAFT_TEST_VALUE={raw}\n", encoding="utf-8")
    _load_dotenv(env)
    assert os.environ["INKCRAFT_TEST_VALUE"] == expected


def test_windows_bundle_leaves_out_private_files() -> None:
    spec = importlib.util.spec_from_file_location("bundle", ROOT / "scripts" / "package_windows_bundle.py")
    assert spec is not None and spec.loader is not None
    bundle = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bundle)
    for name in (".env", ".env.local", "config/mineru.env", "fonts/zhangsan_v1.0.hwfont"):
        assert not bundle.should_include(ROOT / name), name
    for name in (".env.example", "config/mineru.env.example", "fonts/lin_kaishu.hwfont", "frontend/dist/index.html"):
        assert bundle.should_include(ROOT / name), name


def test_lru_cycles_through_every_variant(tmp_path: Path) -> None:
    fonts = tmp_path / "fonts"
    _font(fonts / "w.hwfont", "w-1", variants=6)
    reg = WriterRegistry(fonts)
    sel = VariantSelector(reg.get("w-1"), strategy="lru", no_repeat_window=3)
    rng = np.random.default_rng(0)
    picked = [g.variant_id for g in (sel.select("永", rng) for _ in range(12)) if g is not None]
    assert len(set(picked[:6])) == 6
    assert picked[6:] == picked[:6]
    reg.close()
