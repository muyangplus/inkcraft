"""The thread limit of stroke matching and style training: applied while it runs, gone afterwards."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pytest

from hwbuilder import skel_cpd, style_model
from hwbuilder.blas_threads import single_blas_thread

threadpoolctl = pytest.importorskip("threadpoolctl")


def _threads() -> set[int]:
    return {lib["num_threads"] for lib in threadpoolctl.threadpool_info() if lib["user_api"] == "blas"}


@pytest.fixture
def several() -> set[int]:
    """The usual number of threads. The test run itself may be limited to one, so raise it."""
    controller = threadpoolctl.ThreadpoolController()
    before = {lib.num_threads for lib in controller.lib_controllers}
    for lib in controller.lib_controllers:
        lib.set_num_threads(4)
        lib.clear_controlling_thread() if hasattr(lib, "clear_controlling_thread") else None
    if _threads() != {4}:
        pytest.skip("BLAS without adjustable threads")
    yield {4}
    for lib in controller.lib_controllers:
        lib.set_num_threads(max(before))
        lib.clear_controlling_thread() if hasattr(lib, "clear_controlling_thread") else None


def test_matching_runs_on_one_thread(several, monkeypatch):
    seen: list[set[int]] = []
    solve = np.linalg.solve
    monkeypatch.setattr(skel_cpd.np.linalg, "solve", lambda a, b: (seen.append(_threads()), solve(a, b))[1])
    stroke = np.column_stack([np.linspace(0, 100, 40), np.linspace(0, 60, 40)])
    with ThreadPoolExecutor(3) as pool:  # builds run in worker threads, and may overlap
        results = list(pool.map(lambda _: skel_cpd.align_template_cpd(stroke, [stroke]), range(6)))
    assert all(strokes for strokes, _ in results)
    assert seen and all(threads == {1} for threads in seen)
    assert _threads() == several


def test_style_training_runs_on_one_thread(several, monkeypatch):
    seen: list[set[int]] = []
    solve = np.linalg.solve
    monkeypatch.setattr(style_model.np.linalg, "solve", lambda a, b: (seen.append(_threads()), solve(a, b))[1])
    stroke = np.column_stack([np.linspace(100, 900, 20), np.linspace(200, 700, 20)])
    pairs = [([stroke + i, stroke[::-1]], [stroke + 2 * i, stroke[::-1]]) for i in range(24)]
    assert style_model.WriterStyleModel().fit(pairs).glyph_count == 24
    assert seen and all(threads == {1} for threads in seen)
    assert _threads() == several


def test_limit_ends_with_an_error(several):
    with pytest.raises(ValueError), single_blas_thread():
        assert _threads() == {1}
        raise ValueError
    assert _threads() == several
