"""Remove the files of layouts that nobody needs any more, by itself or when asked to.

A layout goes only if all of this holds: it is not among the ``KEEP_RECENT`` most recently used
ones, was not used within the last hour, no job on record was written from it, no AI assistant is
offering it, and the same document, settings and writers are still there to make it again.

The database decides. A layout is first marked there, in one statement that checks the rules again,
and from then on nobody is given its files; only then are they deleted, by their known names. After
a crash or a file that would not go, the mark is still there and the next run finishes the work.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import json
import logging
from pathlib import Path
import stat
import threading
from typing import Any

from inkcraft.core.db import Database
from inkcraft.update.bundle import write_json

logger = logging.getLogger(__name__)

# Every change of a setting makes a new layout, so this is an evening of trying things out. A page
# takes about 0.4 MB: some 50 MB for three-page documents, 300 MB for twelve-page ones.
KEEP_RECENT = 50
# Longer than any request takes, so what is being opened, exported or started is never removed.
IN_USE = timedelta(hours=1)
FIRST_RUN_DELAY_S = 60.0
INTERVAL_S = 15 * 60.0
SETTINGS_FILE = "storage_settings.json"

_PAGE_FILES = ("page.json", "json", "f32", "f32.headers.json", "gcode", "lmap")


def layout_files(folder: Path, page_count: int) -> Iterator[Path]:
    """Everything the program writes for a layout."""
    yield folder / "meta.json"
    for page in range(page_count):
        for suffix in _PAGE_FILES:
            yield folder / "pages" / f"{page}.{suffix}"


@dataclass(frozen=True)
class Candidate:
    layout_id: str
    page_count: int
    marked: bool  # by an earlier run that did not finish


@dataclass
class CleanupResult:
    cleaned: int = 0
    failed: int = 0
    freed_bytes: int = 0
    interrupted: bool = False  # by writing that started, or the switch


class LayoutCleanup:
    def __init__(
        self,
        *,
        db: Database,
        layouts_dir: Path,
        data_dir: Path,
        is_writing: Callable[[], bool],
        is_offered: Callable[[str], bool],
        can_be_made_again: Callable[[dict[str, Any]], bool],
    ) -> None:
        self._db = db
        self._layouts_dir = layouts_dir
        self._settings_path = data_dir / SETTINGS_FILE
        self._is_writing = is_writing
        self._is_offered = is_offered
        self._can_be_made_again = can_be_made_again
        self._enabled = self._load_enabled()

        self._setting = threading.Lock()  # one change of the switch at a time
        self._step = threading.Lock()  # held while one layout is removed
        self._state = threading.Condition()  # guards the fields below
        self._running = False
        self._asked = False  # someone pressed the button, so the switch does not matter
        self._result = CleanupResult()
        self._stop = threading.Event()
        self._wake = threading.Event()

    # ------------------------------------------------------------------
    # Setting
    # ------------------------------------------------------------------

    def _load_enabled(self) -> bool:
        try:
            raw = json.loads(self._settings_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return True
        except (OSError, ValueError):
            raw = None
        value = raw.get("auto_clean_layouts") if isinstance(raw, dict) else None
        if isinstance(value, bool):
            return value
        # It may have been switched off: rather keep too much.
        logger.warning("Not cleaning up layouts: cannot read %s", self._settings_path)
        return False

    @property
    def enabled(self) -> bool:
        return self._enabled

    def set_enabled(self, enabled: bool) -> None:
        """Once this returns with ``False``, nothing more is removed automatically."""
        with self.switching(enabled):
            pass

    @contextmanager
    def switching(self, enabled: bool | None) -> Iterator[None]:
        """Change the switch; if the body of the ``with`` fails, put it back. ``None`` leaves it alone.

        Switched on, nothing is removed before the body is through.
        """
        if enabled is None:
            yield
            return
        with self._setting:
            before = self._enabled
            if not enabled:
                self._enabled = False  # a running cleanup stops here, even if it gets the lock first
            try:
                self._store(enabled)
                try:
                    yield
                except BaseException:
                    self._store(before)
                    raise
            except BaseException:
                self._enabled = before
                raise
            self._enabled = enabled
        if enabled:
            self._wake.set()

    def _store(self, enabled: bool) -> None:
        with self._step:
            write_json(self._settings_path, {"auto_clean_layouts": enabled})

    # ------------------------------------------------------------------
    # Background
    # ------------------------------------------------------------------

    def start(self) -> None:
        threading.Thread(target=self._run, daemon=True, name="layout-cleanup").start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        with self._state:
            self._state.wait_for(lambda: not self._running, timeout=5)

    def _run(self) -> None:
        self._wake.wait(FIRST_RUN_DELAY_S)
        while not self._stop.is_set():
            self._wake.clear()
            try:
                self.clean(automatic=True)
            except Exception:
                logger.exception("Layout cleanup failed")
            self._wake.wait(INTERVAL_S)

    # ------------------------------------------------------------------
    # Cleaning
    # ------------------------------------------------------------------

    def status(self) -> dict[str, Any]:
        candidates = list(self._candidates())
        return {
            "auto_clean_layouts": self._enabled,
            "keep_recent": KEEP_RECENT,
            "cleanable_count": len(candidates),
            "cleanable_bytes": sum(self._size(c) for c in candidates),
            "writing": self._is_writing(),
        }

    def clean(self, *, automatic: bool = False) -> CleanupResult:
        """Remove what can go. Whoever comes while this runs waits for it and gets the same result."""
        with self._state:
            if not automatic:
                self._asked = True
            if self._running:
                self._state.wait_for(lambda: not self._running)
                return self._result
            self._running = True
        result = CleanupResult()
        try:
            self._clean(result)
        finally:
            with self._state:
                self._running = self._asked = False
                self._result = result
                self._state.notify_all()
        if result.cleaned or result.failed:
            logger.info(
                "Removed %d old layouts (%d bytes), %d incomplete", result.cleaned, result.freed_bytes, result.failed
            )
        return result

    def _may_go_on(self) -> bool:
        return (self._enabled or self._asked) and not self._stop.is_set() and not self._is_writing()

    def _clean(self, result: CleanupResult) -> None:
        if not self._may_go_on():
            result.interrupted = True
            return
        for candidate in self._candidates():
            with self._step:
                if not self._may_go_on():
                    result.interrupted = True
                    return
                self._remove(candidate, result)
        while self._may_go_on() and self._db.delete_superseded_checkpoints():
            self._stop.wait(0.01)  # let others at the database

    def _candidates(self) -> Iterator[Candidate]:
        for layout_id in self._db.list_removable_layouts(
            keep_recent=KEEP_RECENT, unused_since=self._unused_since()
        ):
            row = self._db.get_layout_source(layout_id)
            if row is None or not self._is_own_folder(layout_id):
                continue
            marked = row["files_state"] is not None
            if marked or not self._is_offered(layout_id) and self._can_be_made_again(row):
                yield Candidate(layout_id, row["page_count"], marked)

    @staticmethod
    def _unused_since() -> str:
        return (datetime.now(timezone.utc) - IN_USE).strftime("%Y-%m-%dT%H:%M:%SZ")

    def _is_own_folder(self, layout_id: str) -> bool:
        """Whether the files are where the program put them, and not somewhere a link points to."""
        layouts = self._layouts_dir.parent.resolve() / self._layouts_dir.name
        pages = layouts / layout_id / "pages"
        return layout_id not in ("", ".", "..") and Path(layout_id).name == layout_id and pages.resolve() == pages

    def _remove(self, candidate: Candidate, result: CleanupResult) -> None:
        layout_id = candidate.layout_id
        if not candidate.marked and (
            self._is_offered(layout_id)
            or not self._db.mark_layout_removed(
                layout_id, keep_recent=KEEP_RECENT, unused_since=self._unused_since()
            )
        ):
            return  # used since it was chosen
        freed, complete = self._delete_files(layout_id, candidate.page_count)
        result.freed_bytes += freed
        if complete:
            self._db.finish_layout_removal(layout_id)
            result.cleaned += 1
        else:
            result.failed += 1

    def _delete_files(self, layout_id: str, page_count: int) -> tuple[int, bool]:
        folder = self._layouts_dir / layout_id
        freed, complete = 0, True
        for path in layout_files(folder, page_count):
            try:
                info = path.lstat()
                if not stat.S_ISREG(info.st_mode):
                    complete = False
                    continue
                path.unlink()
                freed += info.st_size
            except FileNotFoundError:
                continue
            except OSError as exc:
                logger.warning("Could not remove %s: %s", path, exc)
                complete = False
        for directory in (folder / "pages", folder):
            try:
                directory.rmdir()
            except OSError:
                break  # holds something that is not ours, or is gone already
        return freed, complete

    def _size(self, candidate: Candidate) -> int:
        total = 0
        for path in layout_files(self._layouts_dir / candidate.layout_id, candidate.page_count):
            try:
                total += path.lstat().st_size
            except OSError:
                continue
        return total
