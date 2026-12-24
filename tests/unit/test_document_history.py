"""How versions of a manuscript are stored, thinned out and kept in step with it."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from inkcraft.core import document_history
from inkcraft.core.document_history import DocumentHistory, VersionNotFound, diff_markdown
from inkcraft.docparse.docir import DocIR
from inkcraft.docparse.service import parse_plain_text


def _doc(text: str) -> DocIR:
    return parse_plain_text("", text, "doc_1")


class _Manuscript:
    """Edits the way `AppContext.save_edit` does."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.now = _doc("0")
        self.history = DocumentHistory(folder)
        self._save()

    def _save(self) -> None:
        (self.folder / "docir.json").write_text(self.now.model_dump_json(), encoding="utf-8")

    def edit(self, text: str) -> None:
        after = _doc(text)
        index = self.history.record(self.now, after, "markdown")
        self.now = after
        self._save()
        if index is not None:
            self.history.commit(index)

    def undo(self) -> bool:
        found = self.history.undo(self.now)
        if found is None:
            return False
        index, self.now = found
        self._save()
        self.history.commit(index)
        return True

    @property
    def text(self) -> str:
        return self.now.blocks[0].inlines[0].text  # type: ignore[union-attr]


@pytest.fixture
def manuscript(tmp_path: Path) -> _Manuscript:
    return _Manuscript(tmp_path)


def _files(folder: Path) -> set[str]:
    return {p.name.removesuffix(".json.gz") for p in (folder / "versions").glob("*.json.gz")}


def test_old_versions_are_thinned_out_to_one_per_hour(
    manuscript: _Manuscript, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(document_history, "KEEP_RECENT", 4)
    clock = datetime(2026, 1, 1, 8, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(document_history, "_now", lambda: clock.isoformat())
    for i in range(1, 25):  # every 10 minutes for four hours
        clock += timedelta(minutes=10)
        manuscript.edit(str(i))
    versions = manuscript.history.overview().versions
    assert _files(manuscript.folder) == {v.version_id for v in versions}
    texts = []
    while manuscript.undo():
        texts.append(manuscript.text)
    # the latest four, the last one of each hour before, and the original
    assert texts == ["23", "22", "21", "17", "11", "5", "0"]


def test_the_number_of_versions_is_limited(manuscript: _Manuscript, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(document_history, "KEEP_RECENT", 2)
    monkeypatch.setattr(document_history, "KEEP_TOTAL", 5)
    clock = datetime(2026, 1, 1, tzinfo=timezone.utc)
    monkeypatch.setattr(document_history, "_now", lambda: clock.isoformat())
    for i in range(1, 12):
        clock += timedelta(days=1)
        manuscript.edit(str(i))
    versions = manuscript.history.overview().versions
    assert len(versions) == 5 == len(_files(manuscript.folder))
    assert versions[-1].action == "original"


def test_undone_versions_are_not_thinned_out(manuscript: _Manuscript, monkeypatch: pytest.MonkeyPatch) -> None:
    for i in range(1, 6):
        manuscript.edit(str(i))
    monkeypatch.setattr(document_history, "KEEP_RECENT", 1)
    while manuscript.undo():
        pass
    for expected in "12345":
        found = manuscript.history.redo(manuscript.now)
        assert found is not None
        index, manuscript.now = found
        manuscript.history.commit(index)
        assert manuscript.text == expected


def test_a_change_made_without_the_history_is_kept(manuscript: _Manuscript) -> None:
    """An older version of the program, or a crash between storing the manuscript and the index."""
    manuscript.edit("1")
    manuscript.now = _doc("别处改的")
    manuscript.edit("2")
    actions = [v.action for v in manuscript.history.overview().versions]
    assert actions == ["markdown", "unrecorded", "markdown", "original"]
    assert manuscript.undo() and manuscript.text == "别处改的"


def test_a_damaged_index_starts_a_new_history(manuscript: _Manuscript) -> None:
    manuscript.edit("1")
    (manuscript.folder / "versions" / "index.json").write_text("{", encoding="utf-8")
    manuscript.edit("2")
    assert manuscript.undo() and manuscript.text == "1"


def test_a_missing_snapshot_is_reported(manuscript: _Manuscript) -> None:
    manuscript.edit("1")
    for path in (manuscript.folder / "versions").glob("*.json.gz"):
        path.unlink()
    with pytest.raises(VersionNotFound):
        manuscript.history.undo(manuscript.now)


def test_diff_tells_what_restoring_would_change() -> None:
    parts = [(p.kind, p.text) for p in diff_markdown("甲\n乙\n丙", "甲\n丁\n丙\n戊")]
    assert parts == [("same", "甲"), ("removed", "乙"), ("added", "丁"), ("same", "丙"), ("added", "戊")]
