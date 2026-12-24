"""Optimize composed pages and write their files, in worker processes for long documents."""

from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import Future, ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
import json
import logging
import multiprocessing
import os
from pathlib import Path
import signal
import threading
from typing import Any

from inkcraft.api.schemas import ComposedPage, LayoutPageSummary, MachineProfile, OptimizeConfig, PagePenRun
from inkcraft.gcode.optimizer import optimize_page
from inkcraft.gcode.pens import group_runs
from inkcraft.layout.export import export_page_f32, export_page_json

logger = logging.getLogger(__name__)

# Strokes the server is spared by handing pages out, all but the largest page. Optimizing 1000 of them
# takes about half a second; starting the workers takes about one, so running ones pay off sooner.
MIN_SPARED_TO_START = 3000
MIN_SPARED_WHEN_RUNNING = 500
MAX_WORKERS = 4


def export_page(
    pages_dir: Path,
    layout_id: str,
    page: ComposedPage,
    optimize: OptimizeConfig,
    profile: MachineProfile,
) -> dict[str, Any]:
    """Optimize one page, write its files, and return its summary."""
    opt_page = optimize_page(page, optimize, profile=profile)
    idx = opt_page.page_index
    # 1. Full ComposedPage model for G-code compilation & framing
    (pages_dir / f"{idx}.page.json").write_text(opt_page.model_dump_json(), encoding="utf-8")
    # 2. Contract v1 paths JSON
    (pages_dir / f"{idx}.json").write_text(
        json.dumps(export_page_json(layout_id, opt_page), ensure_ascii=False), encoding="utf-8"
    )
    # 3. Contract v1 binary Float32 path buffer + headers
    f32_bytes, f32_headers = export_page_f32(opt_page)
    (pages_dir / f"{idx}.f32").write_bytes(f32_bytes)
    (pages_dir / f"{idx}.f32.headers.json").write_text(
        json.dumps(f32_headers, ensure_ascii=False), encoding="utf-8"
    )
    return LayoutPageSummary(
        page_index=opt_page.page_index,
        width_mm=opt_page.width_mm,
        height_mm=opt_page.height_mm,
        bbox=opt_page.bbox,
        stats=opt_page.stats,
        fallback_glyphs=opt_page.fallback_glyphs,
        missing_glyphs=opt_page.missing_glyphs,
        applied_rule_label=opt_page.applied_rule_label,
        background_id=opt_page.background_id,
        background_opacity=opt_page.background_opacity,
        writer_id=opt_page.writer_id,
        placed_blocks=opt_page.placed_blocks,
        pen_runs=[PagePenRun(pen=pen, strokes=n) for pen, n in group_runs(s.pen for s in opt_page.strokes)],
    ).model_dump()


def _init_worker() -> None:
    signal.signal(signal.SIGINT, signal.SIG_IGN)  # Ctrl+C is handled by the server

    def exit_with_server() -> None:
        parent = multiprocessing.parent_process()
        if parent is not None:
            parent.join()
            os._exit(0)

    # A killed server cannot shut its workers down.
    threading.Thread(target=exit_with_server, daemon=True).start()


class PageExporter:
    """Exports the pages of a layout, several at a time when that pays off.

    Path optimization is pure Python and NumPy on small arrays, so threads would only take turns.
    Separate processes use the other CPU cores and leave this one free to stream to the machine.
    """

    def __init__(self) -> None:
        # One core stays free for the server itself.
        self._workers = min(MAX_WORKERS, (os.cpu_count() or 1) - 1)
        self._lock = threading.Lock()
        self._pool: ProcessPoolExecutor | None = None

    def export(
        self,
        pages_dir: Path,
        layout_id: str,
        pages: list[ComposedPage],
        optimize: OptimizeConfig,
        profile: MachineProfile,
        *,
        on_page: Callable[[int, int], None] | None = None,
    ) -> list[dict[str, Any]]:
        """Summaries in page order; the files are the same with and without workers.

        ``on_page`` hears how many of the pages are ready, and may raise to stop.
        """
        ready = on_page or (lambda _done, _total: None)
        if self._workers > 1 and self._worth_sharing(pages):
            pool: ProcessPoolExecutor | None = None
            futures: list[Future[dict[str, Any]]] = []
            try:
                pool = self._get_pool()
                futures = [
                    pool.submit(export_page, pages_dir, layout_id, page, optimize, profile)
                    for page in pages
                ]
                summaries = []
                for f in futures:
                    summaries.append(f.result())
                    ready(len(summaries), len(pages))
                return summaries
            except (BrokenProcessPool, OSError) as exc:
                logger.warning("Page workers unavailable, continuing without them: %s", exc)
                self._discard(pool)
            finally:
                for f in futures:
                    f.cancel()
        summaries = []
        for page in pages:
            summaries.append(export_page(pages_dir, layout_id, page, optimize, profile))
            ready(len(summaries), len(pages))
        return summaries

    def _worth_sharing(self, pages: list[ComposedPage]) -> bool:
        strokes = [len(page.strokes) for page in pages]
        with self._lock:
            enough = MIN_SPARED_TO_START if self._pool is None else MIN_SPARED_WHEN_RUNNING
        return sum(strokes) - max(strokes, default=0) >= enough

    def _get_pool(self) -> ProcessPoolExecutor:
        with self._lock:
            if self._pool is None:
                self._pool = ProcessPoolExecutor(
                    self._workers,
                    # Forking a process that runs threads can deadlock the child.
                    mp_context=multiprocessing.get_context("spawn"),
                    initializer=_init_worker,
                )
            return self._pool

    def _discard(self, pool: ProcessPoolExecutor | None) -> None:
        with self._lock:
            if self._pool is pool:
                self._pool = None
        if pool is not None:
            pool.shutdown(wait=False, cancel_futures=True)

    def close(self) -> None:
        with self._lock:
            pool = self._pool
        self._discard(pool)
