"""Versions of a manuscript, kept next to it, for undoing edits and returning to an earlier state.

``versions/index.json`` lists the versions; each one is a gzipped DocIR snapshot. Every version knows
the one it was made from (``parent``), which is what undo goes back to. Undone versions stay in the
list, so an edit made after undoing never destroys them.
"""

from __future__ import annotations

from datetime import datetime, timezone
import difflib
import gzip
import hashlib
import logging
import os
from pathlib import Path
from typing import Literal
import uuid

from pydantic import BaseModel, Field, ValidationError

from inkcraft.docparse.docir import DocIR
from inkcraft.docparse.markdown_codec import docir_to_markdown

logger = logging.getLogger(__name__)

DocumentAction = Literal[
    "original",  # the manuscript as it was before its first recorded edit
    "markdown",
    "blocks",
    "object",
    "image_style",
    "formula",
    "pinyin",
    "restore",
    "unrecorded",  # found changed, e.g. by a version of the program without a history
]

KEEP_RECENT = 60  # the latest versions are all kept, older ones thinned out to one per hour
KEEP_TOTAL = 200


class DocumentVersion(BaseModel):
    version_id: str
    saved_at: str
    action: DocumentAction
    chars: int  # without white space
    restored_from: str | None = None  # saved_at of the version that was brought back


class _Entry(DocumentVersion):
    fingerprint: str
    parent: str | None = None


class _Index(BaseModel):
    current: str
    redo: list[str] = Field(default_factory=list)  # undone versions, the next one to redo last
    versions: list[_Entry]  # oldest first

    def entry(self, version_id: str) -> _Entry | None:
        return next((v for v in self.versions if v.version_id == version_id), None)


class DocumentVersions(BaseModel):
    versions: list[DocumentVersion] = Field(default_factory=list)  # newest first; empty before the first edit
    current: str | None = None
    can_undo: bool = False
    can_redo: bool = False


class VersionNotFound(LookupError):
    pass


def _write_atomic(path: Path, content: bytes) -> None:
    tmp = path.with_name(f".{path.name}.tmp")
    try:
        tmp.write_bytes(content)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _fingerprint(doc: DocIR) -> str:
    """Equal for equal content. Block ids do not count: parsing Markdown again makes new ones."""
    content = doc.model_dump_json(include={"pages", "blocks"}, exclude={"blocks": {"__all__": {"block_id"}}})
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def _count_chars(doc: DocIR) -> int:
    return len("".join(docir_to_markdown(doc).split()))


class DocumentHistory:
    """The versions of one manuscript. Use on the document thread only."""

    def __init__(self, doc_dir: Path) -> None:
        self._docir_path = doc_dir / "docir.json"
        self._dir = doc_dir / "versions"
        self._index_path = self._dir / "index.json"

    # Reading ----------------------------------------------------------

    def overview(self) -> DocumentVersions:
        index = self._read_index()
        if index is None:
            return DocumentVersions()
        current = index.entry(index.current)
        return DocumentVersions(
            versions=[DocumentVersion(**v.model_dump(exclude={"fingerprint", "parent"})) for v in index.versions[::-1]],
            current=index.current,
            can_undo=current is not None and current.parent is not None,
            can_redo=bool(index.redo),
        )

    def load(self, version_id: str) -> DocIR:
        index = self._read_index()
        # Only ids from the index become file names
        if index is None or index.entry(version_id) is None:
            raise VersionNotFound(version_id)
        return self._read_snapshot(version_id)

    # Changing ---------------------------------------------------------
    # Each returns the index to pass to `commit` once the manuscript itself is stored, so that a
    # crash in between leaves a manuscript that differs from the index; `_synced` then records it.

    def record(self, before: DocIR, after: DocIR, action: DocumentAction) -> _Index | None:
        """Add ``after`` as the version following ``before``. None if nothing changed."""
        if _fingerprint(after) == _fingerprint(before):
            return None
        index = self._synced(before)
        self._append(index, after, action)
        return index

    def undo(self, now: DocIR) -> tuple[_Index, DocIR] | None:
        if self._read_index() is None:
            return None
        index = self._synced(now)
        current = index.entry(index.current)
        if current is None or current.parent is None:
            return None
        doc = self._read_snapshot(current.parent)
        index.redo.append(index.current)
        index.current = current.parent
        return index, doc

    def redo(self, now: DocIR) -> tuple[_Index, DocIR] | None:
        if self._read_index() is None:
            return None
        index = self._synced(now)
        if not index.redo:
            return None
        doc = self._read_snapshot(index.redo[-1])
        index.current = index.redo.pop()
        return index, doc

    def restore(self, now: DocIR, version_id: str) -> tuple[_Index, DocIR] | None:
        """Bring a version back as a new one, so that this can be undone too. None if it is the present state."""
        doc = self.load(version_id)
        index = self._synced(now)
        source = index.entry(version_id)
        assert source is not None
        if _fingerprint(doc) == _fingerprint(now):
            return None
        self._append(index, doc, "restore", restored_from=source.restored_from or source.saved_at)
        return index, doc

    def commit(self, index: _Index) -> None:
        # Not in the middle of undoing, which would take away the next steps
        dropped = [] if index.redo else _thin_out(index)
        _write_atomic(self._index_path, index.model_dump_json().encode("utf-8"))
        for version_id in dropped:
            self._snapshot_path(version_id).unlink(missing_ok=True)

    # Internals --------------------------------------------------------

    def _snapshot_path(self, version_id: str) -> Path:
        return self._dir / f"{version_id}.json.gz"

    def _read_index(self) -> _Index | None:
        try:
            return _Index.model_validate_json(self._index_path.read_bytes())
        except FileNotFoundError:
            return None
        except ValidationError as exc:
            logger.warning("文稿历史索引损坏，重新开始记录: %s (%s)", self._index_path, exc)
            return None

    def _read_snapshot(self, version_id: str) -> DocIR:
        try:
            return DocIR.model_validate_json(gzip.decompress(self._snapshot_path(version_id).read_bytes()))
        except (OSError, EOFError, ValueError) as exc:
            logger.warning("文稿历史版本无法读取: %s (%s)", version_id, exc)
            raise VersionNotFound(version_id) from exc

    def _synced(self, doc: DocIR) -> _Index:
        """The index with ``doc``, the manuscript as stored, as its current version."""
        index = self._read_index()
        if index is None:
            modified = datetime.fromtimestamp(self._docir_path.stat().st_mtime, timezone.utc)
            entry = self._store(doc, "original", None)
            entry.saved_at = modified.isoformat(timespec="milliseconds").replace("+00:00", "Z")
            return _Index(current=entry.version_id, versions=[entry])
        current = index.entry(index.current)
        fingerprint = _fingerprint(doc)
        if current is not None and current.fingerprint != fingerprint:
            # A new version of the program may only have added fields to the document format
            try:
                current.fingerprint = _fingerprint(self._read_snapshot(current.version_id))
            except VersionNotFound:
                pass
        if current is None or current.fingerprint != fingerprint:
            self._append(index, doc, "unrecorded")
        return index

    def _store(
        self, doc: DocIR, action: DocumentAction, parent: str | None, restored_from: str | None = None
    ) -> _Entry:
        version_id = uuid.uuid4().hex[:12]
        self._dir.mkdir(parents=True, exist_ok=True)
        _write_atomic(self._snapshot_path(version_id), gzip.compress(doc.model_dump_json().encode("utf-8"), 6))
        return _Entry(
            version_id=version_id,
            saved_at=_now(),
            action=action,
            chars=_count_chars(doc),
            restored_from=restored_from,
            fingerprint=_fingerprint(doc),
            parent=parent,
        )

    def _append(
        self, index: _Index, doc: DocIR, action: DocumentAction, *, restored_from: str | None = None
    ) -> None:
        entry = self._store(doc, action, index.current, restored_from)
        index.versions.append(entry)
        index.current = entry.version_id
        index.redo.clear()


def _thin_out(index: _Index) -> list[str]:
    """Drop old versions from the index and return their ids; undo then skips over them."""
    older = index.versions[:-KEEP_RECENT]
    # The first one is the manuscript as it was imported
    protected = {index.versions[0].version_id, index.current, *index.redo}
    dropped: list[_Entry] = []
    kept: list[_Entry] = []
    for entry, following in zip(older, index.versions[1:]):
        last_of_hour = entry.saved_at[:13] != following.saved_at[:13]
        (kept if last_of_hour or entry.version_id in protected else dropped).append(entry)
    excess = len(kept) + len(index.versions) - len(older) - KEEP_TOTAL
    for entry in [e for e in kept if e.version_id not in protected][: max(0, excess)]:
        kept.remove(entry)
        dropped.append(entry)
    if not dropped:
        return []
    parents = {e.version_id: e.parent for e in dropped}
    index.versions = kept + index.versions[len(older) :]
    for entry in index.versions:
        while entry.parent in parents:
            entry.parent = parents[entry.parent]
    return list(parents)


class DiffPart(BaseModel):
    kind: Literal["same", "added", "removed"]
    text: str


def diff_markdown(current: str, version: str) -> list[DiffPart]:
    """What bringing ``version`` back would add to and remove from the current text, by lines."""
    a, b = current.splitlines(), version.splitlines()
    parts: list[DiffPart] = []
    for tag, a0, a1, b0, b1 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag == "equal":
            parts.append(DiffPart(kind="same", text="\n".join(a[a0:a1])))
            continue
        if a1 > a0:
            parts.append(DiffPart(kind="removed", text="\n".join(a[a0:a1])))
        if b1 > b0:
            parts.append(DiffPart(kind="added", text="\n".join(b[b0:b1])))
    return parts
