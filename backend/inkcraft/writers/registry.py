"""Hot-swappable .hwfont writer registry with optional watchdog filesystem monitoring."""

from __future__ import annotations

import logging
import os
from pathlib import Path
import shutil
import threading
from typing import Callable

from hwfont_sdk import HwFontMeta, HwFontReader

logger = logging.getLogger(__name__)


def is_demo_writer(meta: HwFontMeta) -> bool:
    """Whether the font is one of the samples that ship with the program."""
    return "generate_demo_writers" in (meta.builder or "")


def _recency(path: Path) -> tuple[int, str]:
    return path.stat().st_mtime_ns, path.name


def _stamp(path: Path) -> tuple[int, int, int]:
    stat = path.stat()
    return stat.st_mtime_ns, stat.st_size, stat.st_ino


class WriterRegistry:
    """Manages loaded .hwfont writers, active writer hot-swap, import, and deletion."""

    def __init__(
        self,
        fonts_dir: Path,
        *,
        on_change: Callable[[str | None], None] | None = None,
        on_update: Callable[[str], None] | None = None,
    ) -> None:
        self.fonts_dir = Path(fonts_dir).resolve()
        self.fonts_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._readers: dict[str, HwFontReader] = {}
        self._active_writer_id: str | None = None
        self._on_change = on_change
        self._on_update = on_update  # the glyphs of a loaded writer were replaced on disk
        self._stamps: dict[Path, tuple[int, int, int]] = {}
        self._observer = None
        self.rescan()

    def rescan(self) -> list[HwFontMeta]:
        """Scan fonts_dir for valid .hwfont files, adding new ones and pruning removed ones."""
        with self._lock:
            existing_paths = {p.resolve() for p in self.fonts_dir.glob("*.hwfont") if p.is_file()}
            # Close readers whose backing file disappeared
            for wid, reader in list(self._readers.items()):
                if reader.path not in existing_paths:
                    reader.close()
                    del self._readers[wid]

            updated = self._reload_overwritten()
            loaded_paths = {r.path for r in self._readers.values()}
            for path in sorted(existing_paths):
                if path in loaded_paths:
                    continue
                try:
                    reader = self._open(path)
                    wid = reader.meta.writer_id
                    current = self._readers.get(wid)
                    if current is not None:
                        # Two files for one writer: always settle on the same (newest) one
                        if _recency(path) <= _recency(current.path):
                            reader.close()
                            continue
                        current.close()
                    self._readers[wid] = reader
                except Exception as exc:
                    logger.warning("Skipping invalid .hwfont file %s: %s", path.name, exc)

            if self._active_writer_id not in self._readers:
                user_wids = [
                    wid
                    for wid, r in self._readers.items()
                    if not is_demo_writer(r.meta)
                ]
                self._active_writer_id = (
                    user_wids[0] if user_wids else next(iter(self._readers.keys()), None)
                )

            metas = [r.meta for r in self._readers.values()]
        if self._on_update is not None:
            for wid in updated:
                self._on_update(wid)
        return metas

    def _open(self, path: Path) -> HwFontReader:
        stamp = _stamp(path)  # taken first, so that a change while opening is noticed later
        reader = HwFontReader(path)
        self._stamps[reader.path] = stamp
        return reader

    def _reload_overwritten(self) -> list[str]:
        """Load again the fonts whose file was overwritten; returns the writers that got new glyphs."""
        updated: list[str] = []
        for wid, reader in list(self._readers.items()):
            fresh: HwFontReader | None = None
            try:
                if _stamp(reader.path) == self._stamps.get(reader.path):
                    continue
                before = self._stamps.get(reader.path)
                fresh = self._open(reader.path)
                if not fresh.verify().ok:
                    raise ValueError("verification failed")
            except Exception as exc:  # most likely still being copied: the next change tries again
                logger.warning("Not loading the changed font file %s yet: %s", reader.path.name, exc)
                if fresh is not None:
                    fresh.close()
                    if before is not None:
                        self._stamps[reader.path] = before
                continue
            # The old reader is only let go, not closed: a layout may still be using it
            del self._readers[wid]
            new_wid = fresh.meta.writer_id
            other = self._readers.get(new_wid)
            if other is not None and _recency(other.path) > _recency(fresh.path):
                fresh.close()
                continue
            self._readers[new_wid] = fresh
            if self._active_writer_id == wid:
                self._active_writer_id = new_wid
            updated.append(new_wid)
        return updated

    def start_watching(self) -> None:
        """Start optional watchdog filesystem observer for hot-plugging .hwfont files."""
        try:
            from watchdog.events import FileSystemEventHandler
            from watchdog.observers import Observer
        except ImportError:
            return

        registry = self

        class _Handler(FileSystemEventHandler):
            def on_any_event(self, event) -> None:  # type: ignore[override]
                if event.event_type in ("opened", "closed_no_write"):
                    return  # only reading, which a rescan does itself
                paths = (event.src_path, getattr(event, "dest_path", ""))
                if any(str(p).endswith(".hwfont") for p in paths):
                    registry.rescan()

        obs = Observer()
        obs.schedule(_Handler(), str(self.fonts_dir), recursive=False)
        obs.daemon = True
        obs.start()
        self._observer = obs

    def stop_watching(self) -> None:
        if self._observer is not None:
            self._observer.stop()
            self._observer.join(timeout=2.0)
            self._observer = None

    @property
    def active_writer_id(self) -> str | None:
        with self._lock:
            return self._active_writer_id

    def list_writers(self) -> list[HwFontMeta]:
        with self._lock:
            return [r.meta for r in self._readers.values()]

    def get(self, writer_id: str | None = None) -> HwFontReader | None:
        with self._lock:
            wid = writer_id or self._active_writer_id
            if wid is None:
                return None
            return self._readers.get(wid)

    def set_active(self, writer_id: str) -> HwFontMeta:
        with self._lock:
            if writer_id not in self._readers:
                raise KeyError(f"Writer not found: {writer_id}")
            self._active_writer_id = writer_id
            meta = self._readers[writer_id].meta
        if self._on_change is not None:
            self._on_change(writer_id)
        return meta

    def import_file(self, temp_path: Path, filename: str) -> HwFontMeta:
        """Validate, copy into fonts_dir, and load a newly uploaded .hwfont file."""
        safe_name = Path(filename).name
        if not safe_name.endswith(".hwfont"):
            safe_name = f"{safe_name}.hwfont"

        # Validate first before copying into fonts_dir
        with HwFontReader(temp_path) as probe:
            report = probe.verify()
            if not report.ok:
                raise ValueError(f"Invalid .hwfont file: {'; '.join(report.errors)}")
            wid = probe.meta.writer_id

        with self._lock:
            dest = self._free_path(safe_name, wid)
            replaced = self._files_of(wid)
            # Not *.hwfont: the folder watcher must not load the unfinished copy
            staged = dest.with_name(f"{dest.name}.new")
            try:
                shutil.copy2(temp_path, staged)  # a full disk shows here, with the old font still in place
                if wid in self._readers:  # Release the file; a layout may still be using it
                    self._readers.pop(wid).detach()
                os.replace(staged, dest)
            finally:
                staged.unlink(missing_ok=True)
            reader = self._open(dest)
            self._readers[reader.meta.writer_id] = reader
            # The new version is in place: drop older files of the same writer
            for old_path in replaced:
                if old_path != reader.path:
                    old_path.unlink(missing_ok=True)
            if self._active_writer_id is None:
                self._active_writer_id = reader.meta.writer_id
            return reader.meta

    def replace_file(self, writer_id: str, new_file: Path) -> HwFontMeta:
        """Swap the loaded file of ``writer_id`` for a new version of the same writer.

        ``new_file`` is copied next to the old one first, so the swap is a single rename: a crash leaves
        either version whole. Layouts being composed keep reading the old version from memory.
        """
        with HwFontReader(new_file) as probe:
            report = probe.verify()
            if not report.ok or probe.meta.writer_id != writer_id:
                raise ValueError(f"字库校验未通过，未替换：{'; '.join(report.errors) or '书写者不一致'}")
        with self._lock:
            old = self._readers.get(writer_id)
            if old is None:
                raise KeyError(f"Writer not found: {writer_id}")
            # Not *.hwfont: the folder watcher must not load the unfinished copy
            staged = old.path.with_name(f"{old.path.name}.new")
            try:
                shutil.copyfile(new_file, staged)
                old.detach()  # Windows cannot replace a file that is open
                os.replace(staged, old.path)
            finally:
                staged.unlink(missing_ok=True)
                # Also after a failed swap: load whichever version is in place
                self._readers[writer_id] = self._open(old.path)
            return self._readers[writer_id].meta

    def delete(self, writer_id: str, *, protected_ids: set[str] | None = None) -> bool:
        with self._lock:
            if writer_id not in self._readers:
                raise KeyError(f"Writer not found: {writer_id}")
            if writer_id == self._active_writer_id or (
                protected_ids and writer_id in protected_ids
            ):
                raise PermissionError("Cannot delete active or in-use writer")
            reader = self._readers.pop(writer_id)
            paths = {reader.path, *self._files_of(writer_id)}
            reader.close()
            for path in paths:
                path.unlink(missing_ok=True)
            return True

    def _free_path(self, filename: str, writer_id: str) -> Path:
        """Where to put a font of ``writer_id``: never over another writer's file."""
        own = {p.name for p in self._files_of(writer_id)}
        stem, n, path = Path(filename).stem, 2, self.fonts_dir / filename
        while path.exists() and path.name not in own:
            path = self.fonts_dir / f"{stem}_{n}.hwfont"
            n += 1
        return path

    def unused_name(self, name: str) -> str:
        """``name``, or ``name (2)`` and so on when a loaded writer is already called that."""
        taken = {m.writer_name for m in self.list_writers()}
        unique, n = name, 2
        while unique in taken:
            unique = f"{name} ({n})"
            n += 1
        return unique

    def _files_of(self, writer_id: str) -> list[Path]:
        """Every file in fonts_dir belonging to ``writer_id``, loaded or not."""
        found: list[Path] = []
        for path in self.fonts_dir.glob("*.hwfont"):
            try:
                with HwFontReader(path) as probe:
                    if probe.meta.writer_id == writer_id:
                        found.append(probe.path)
            except Exception as exc:
                logger.debug("Ignoring unreadable .hwfont file %s: %s", path.name, exc)
        return found

    def close(self) -> None:
        self.stop_watching()
        with self._lock:
            for r in self._readers.values():
                r.close()
            self._readers.clear()
