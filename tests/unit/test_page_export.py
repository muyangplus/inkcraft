"""Page workers must produce the same files as the server process, and never lose a layout."""

from __future__ import annotations

import os
from pathlib import Path

import numpy as np
import pytest

from inkcraft.api.schemas import ComposedPage, MachineProfile, OptimizeConfig, PageStats, StrokeItem
from inkcraft.core.page_export import MIN_PAGES, PageExporter


def _pages(count: int) -> list[ComposedPage]:
    rng = np.random.default_rng(3)
    pages = []
    for index in range(count):
        starts = rng.uniform(20.0, 180.0, size=(40, 2))
        strokes = [
            StrokeItem(
                id=i,
                block_id="b",
                kind="text",
                pts=[round(float(v), 2) for v in (*p, *(p + rng.normal(0.0, 3.0, size=2)))],
            )
            for i, p in enumerate(starts)
        ]
        pages.append(
            ComposedPage(
                page_index=index,
                width_mm=210.0,
                height_mm=297.0,
                bbox=[0.0, 0.0, 210.0, 297.0],
                strokes=strokes,
                stats=PageStats(draw_mm=0.0, travel_mm=0.0, stroke_count=len(strokes), est_s=0.0),
            )
        )
    return pages


def _export(exporter: PageExporter, out: Path) -> tuple[list[dict], dict[str, bytes]]:
    out.mkdir()
    pages = _pages(MIN_PAGES)
    summaries = exporter.export(out, "ly_test", pages, OptimizeConfig(), MachineProfile())
    return summaries, {p.name: p.read_bytes() for p in out.iterdir()}


@pytest.fixture
def expected(tmp_path: Path) -> tuple[list[dict], dict[str, bytes]]:
    exporter = PageExporter()
    exporter._workers = 1
    result = _export(exporter, tmp_path / "expected")
    assert exporter._pool is None
    return result


def test_workers_write_identical_pages(tmp_path: Path, expected) -> None:
    exporter = PageExporter()
    exporter._workers = 2
    try:
        assert _export(exporter, tmp_path / "parallel") == expected
        assert exporter._pool is not None
    finally:
        exporter.close()


def test_layout_survives_dead_workers(tmp_path: Path, expected) -> None:
    exporter = PageExporter()
    exporter._workers = 2
    try:
        exporter._get_pool().submit(os._exit, 1).exception(timeout=60)
        assert _export(exporter, tmp_path / "broken") == expected
        assert exporter._pool is None  # the next layout starts fresh workers
        assert _export(exporter, tmp_path / "again") == expected
        assert exporter._pool is not None
    finally:
        exporter.close()
