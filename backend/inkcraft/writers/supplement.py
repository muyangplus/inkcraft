"""Records of supplement sheets and the merges made from them, with one backup per merge.

Everything is kept in files below `data/font_builder/`, so a sheet can be scanned days after it was
printed: `sheets/<sheet_id>/supplement.json` next to the sheet itself, and
`supplements/<merge_id>.json` with the font as it was before that merge.
"""

from __future__ import annotations

from datetime import datetime, timezone
from functools import lru_cache
import json
import logging
from pathlib import Path
import shutil
import tempfile
import threading
from typing import Any, Literal
import uuid

from hwfont_sdk import HwFontMeta, HwFontReader
from hwfont_sdk.edits import carry_edits, edited_variants, lost_edits, unedited_sha256
from inkcraft.writers.registry import WriterRegistry

logger = logging.getLogger(__name__)

DEMO_BUILDER = "generate_demo_writers"
KEEP_BACKUPS = 5  # per writer


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


class EditsWouldBeLost(Exception):
    """Restoring would drop characters that were adjusted by hand."""

    def __init__(self, chars: list[str]) -> None:
        super().__init__("".join(chars))
        self.chars = chars


@lru_cache(maxsize=32)
def _unedited_sha(path: Path, _content_sha: str) -> str:
    return unedited_sha256(path)


def is_demo_writer(meta: HwFontMeta) -> bool:
    """Demo fonts belong to the repository: they are never modified."""
    return DEMO_BUILDER in (meta.builder or "")


def needs_writing(reader: HwFontReader, ch: str) -> bool:
    """Whether a handwritten `ch` would go into this font: it lacks it, or only has a generated one."""
    return not reader.has(ch) or ch in reader.auto_generated()


def _write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def _read_all(paths: list[Path]) -> list[dict[str, Any]]:
    """Valid records, newest first."""
    found = []
    for path in paths:
        try:
            found.append(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError) as exc:
            logger.warning("Ignoring unreadable record %s: %s", path.name, exc)
    return sorted(found, key=lambda r: r["created_at"], reverse=True)


class SupplementStore:
    def __init__(self, root: Path, writers: WriterRegistry) -> None:
        self.sheets_dir = root / "sheets"
        self.merges_dir = root / "supplements"
        self._writers = writers
        # Held while a font is being supplemented or restored: one at a time
        self.busy = threading.Lock()

    # -- sheets ---------------------------------------------------------

    @staticmethod
    def sheet_code(sheet_id: str) -> str:
        return sheet_id[-6:].upper()

    def add_sheet(self, sheet_id: str, meta: HwFontMeta, chars: list[str], repeats: int, pages: int) -> dict[str, Any]:
        record = {
            "sheet_id": sheet_id,
            "writer_id": meta.writer_id,
            "writer_name": meta.writer_name,
            "chars": chars,
            "repeats": repeats,
            "page_count": pages,
            "created_at": _now(),
        }
        _write_json(self.sheets_dir / sheet_id / "supplement.json", record)
        return record

    def get_sheet(self, sheet_id: str) -> dict[str, Any] | None:
        found = _read_all([p for p in [self.sheets_dir / sheet_id / "supplement.json"] if p.is_file()])
        return found[0] if found else None

    def list_sheets(self) -> list[dict[str, Any]]:
        return _read_all(list(self.sheets_dir.glob("*/supplement.json")))

    def describe_sheet(self, record: dict[str, Any]) -> dict[str, Any]:
        source = self._writers.get(record["writer_id"])
        target_id = self.target_writer(record["writer_id"])
        reader = self._writers.get(target_id) if target_id else source
        return {
            **record,
            "code": self.sheet_code(record["sheet_id"]),
            "target_writer_id": target_id,
            "creates_writer": target_id is None and source is not None,
            "writer_available": reader is not None,
            "remaining": [ch for ch in record["chars"] if reader is None or needs_writing(reader, ch)],
            "pdf_url": f"/api/v1/font-builder/sheets/{record['sheet_id']}/pdf",
        }

    def target_writer(self, writer_id: str) -> str | None:
        """The loaded writer that a supplement for `writer_id` goes into; None if there is none yet.

        For a demo font that is the copy an earlier supplement made of it.
        """
        reader = self._writers.get(writer_id)
        if reader is not None and not is_demo_writer(reader.meta):
            return writer_id
        for merge in self._merges():
            if merge["source_writer_id"] == writer_id and self._writers.get(merge["writer_id"]) is not None:
                return merge["writer_id"]
        return None

    # -- merges ---------------------------------------------------------

    def _merges(self) -> list[dict[str, Any]]:
        return _read_all(list(self.merges_dir.glob("*.json")))

    def _backup(self, merge_id: str) -> Path:
        # Not *.hwfont, so nobody mistakes it for a font in use
        return self.merges_dir / f"{merge_id}.backup"

    def commit(
        self,
        *,
        source_writer_id: str,
        merged_file: Path,
        base_sha: str,
        added: list[str],
        kind: Literal["scan", "autofill", "copy"] = "scan",
        sheet_id: str | None = None,
    ) -> tuple[HwFontMeta, dict[str, Any]]:
        """Back up the current font and put `merged_file` in its place (or add it as a new writer)."""
        with HwFontReader(merged_file) as probe:
            merged = probe.meta
        current = self._writers.get(merged.writer_id)
        if current is not None and current.meta.content_sha256 != base_sha:
            raise RuntimeError("补字期间字库被更换了，没有改动新字库，请重新操作。")
        merge_id = f"sup_{uuid.uuid4().hex[:10]}"
        record = {
            "merge_id": merge_id,
            "kind": kind,
            "sheet_id": sheet_id,
            "source_writer_id": source_writer_id,
            "writer_id": merged.writer_id,
            "writer_name": merged.writer_name,
            "added": added,
            "after_sha": merged.content_sha256,
            "after_unedited_sha": unedited_sha256(merged_file),
            "created_writer": current is None,
            "created_at": _now(),
        }
        self.merges_dir.mkdir(parents=True, exist_ok=True)
        try:
            if current is not None:
                shutil.copyfile(current.path, self._backup(merge_id))
            # Recorded first: after a crash the record of a swap that never happened matches no font
            _write_json(self.merges_dir / f"{merge_id}.json", record)
            if current is not None:
                meta = self._writers.replace_file(merged.writer_id, merged_file)
            else:
                meta = self._writers.import_file(merged_file, merged_file.name)
        except BaseException:
            self._forget(merge_id)
            raise
        for old in [m for m in self._merges() if m["writer_id"] == meta.writer_id][KEEP_BACKUPS:]:
            self._backup(old["merge_id"]).unlink(missing_ok=True)
        return meta, record

    def _unchanged_since(self, merge: dict[str, Any], reader: HwFontReader) -> bool:
        """Whether nothing but adjustments of single variants happened to the font after `merge`."""
        sha = reader.meta.content_sha256
        # Records from before variants could be adjusted: the font had no adjustments then
        unedited = merge.get("after_unedited_sha", merge["after_sha"])
        return sha == merge["after_sha"] or _unedited_sha(reader.path, sha) == unedited

    def restorable(self) -> list[dict[str, Any]]:
        """The last merge of every writer whose font has not changed since, except for adjustments."""
        found: dict[str, dict[str, Any]] = {}
        for merge in self._merges():
            reader = self._writers.get(merge["writer_id"])
            if (
                merge["writer_id"] not in found
                and reader is not None
                and merge.get("kind") != "copy"  # nothing was added; the copy can simply be deleted
                and self._unchanged_since(merge, reader)
                and (merge["created_writer"] or self._backup(merge["merge_id"]).is_file())
            ):
                found[merge["writer_id"]] = merge
        return list(found.values())

    def restore(self, merge_id: str, *, discard_edits: bool = False) -> dict[str, Any]:
        """Undo a merge listed by `restorable`; raises KeyError for any other.

        Adjustments made to other characters since are kept. Raises EditsWouldBeLost if some belong
        to characters that go away, unless `discard_edits`.
        """
        merge = next((m for m in self.restorable() if m["merge_id"] == merge_id), None)
        if merge is None:
            raise KeyError(merge_id)
        reader = self._writers.get(merge["writer_id"])
        assert reader is not None  # or it would not be restorable
        current, backup = reader.path, self._backup(merge_id)
        edited = edited_variants(current)
        lost = sorted(set(edited.values())) if merge["created_writer"] else lost_edits(backup, current)
        if lost and not discard_edits:
            raise EditsWouldBeLost(lost)
        if merge["created_writer"]:
            if self._writers.active_writer_id == merge["writer_id"]:
                others = [m.writer_id for m in self._writers.list_writers() if m.writer_id != merge["writer_id"]]
                source = merge["source_writer_id"]
                if not others:
                    raise PermissionError("这是唯一的书写者，不能移除")
                self._writers.set_active(source if source in others else others[0])
            self._writers.delete(merge["writer_id"])
        elif edited or edited_variants(backup):
            with tempfile.TemporaryDirectory(dir=self.merges_dir) as tmp:
                restored = Path(tmp) / "restored.hwfont"
                carry_edits(backup, current, restored)
                self._writers.replace_file(merge["writer_id"], restored)
        else:
            self._writers.replace_file(merge["writer_id"], backup)
        self._forget(merge_id)
        return merge

    def _forget(self, merge_id: str) -> None:
        (self.merges_dir / f"{merge_id}.json").unlink(missing_ok=True)
        self._backup(merge_id).unlink(missing_ok=True)
