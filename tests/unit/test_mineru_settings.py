"""MINERU_* environment settings must reach the MinerU subprocess."""

from __future__ import annotations

from pathlib import Path

import pymupdf
import pytest

from inkcraft.docparse import mineru_worker
from inkcraft.docparse.mineru_worker import MinerUExecutionError, run_mineru_pipeline


@pytest.fixture
def calls(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, int, int]]:
    """Record (device, vram, pages) per MinerU invocation; every GPU attempt fails."""
    for name in ("MINERU_CHUNK_PAGES", "MINERU_VIRTUAL_VRAM_SIZE", "MINERU_DEVICE_MODE"):
        monkeypatch.delenv(name, raising=False)
    seen: list[tuple[str, int, int]] = []

    def _fake(_bin, chunk_pdf, _out, *, device_mode, virtual_vram_gb, **_kw):
        with pymupdf.open(str(chunk_pdf)) as doc:
            seen.append((device_mode, virtual_vram_gb, len(doc)))
        if device_mode != "cpu":
            raise MinerUExecutionError("out of memory")
        return [], []

    monkeypatch.setattr(mineru_worker, "_invoke_mineru_chunk", _fake)
    monkeypatch.setattr(mineru_worker, "find_mineru_executable", lambda _bin=None: Path("mineru"))
    return seen


def _run(tmp_path: Path, pages: int) -> mineru_worker.MinerUResult:
    pdf = tmp_path / "in.pdf"
    with pymupdf.open() as doc:
        for _ in range(pages):
            doc.new_page()
        doc.save(str(pdf))
    return run_mineru_pipeline(pdf, tmp_path / "work")


def test_defaults(tmp_path: Path, calls: list[tuple[str, int, int]]) -> None:
    _run(tmp_path, 1)
    assert calls == [("cuda", 8, 1), ("cpu", 4, 1)]


def test_vram_and_chunk_size_come_from_the_environment(
    tmp_path: Path, calls: list[tuple[str, int, int]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MINERU_VIRTUAL_VRAM_SIZE", "3")
    monkeypatch.setenv("MINERU_CHUNK_PAGES", "2")
    _run(tmp_path, 3)
    assert calls[0] == ("cuda", 3, 2)
    assert max(pages for _, _, pages in calls) == 2
    # The retry tier must not raise the budget above what the user allowed.
    assert all(vram <= 3 for device, vram, _ in calls if device == "cuda")


def test_cpu_mode_never_touches_the_gpu(
    tmp_path: Path, calls: list[tuple[str, int, int]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MINERU_DEVICE_MODE", "cpu")
    assert _run(tmp_path, 2).used_cpu_fallback
    assert calls == [("cpu", 4, 2)]


def test_invalid_number_falls_back_to_the_default(
    tmp_path: Path, calls: list[tuple[str, int, int]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MINERU_VIRTUAL_VRAM_SIZE", "很多")
    _run(tmp_path, 1)
    assert calls[0] == ("cuda", 8, 1)
