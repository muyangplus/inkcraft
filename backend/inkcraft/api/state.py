"""Shared FastAPI application state container and unified API error type."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from functools import partial
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import shutil
import threading
from typing import Any, TypeVar

from hwfont_sdk.reader import HwFontReader
from inkcraft.ai_writing.service import AiWritingService
from inkcraft.api.schemas import (
    BatchInfo,
    BatchRecordInput,
    ComposedPage,
    LayoutConfig,
    MachineProfile,
)
from inkcraft.config import Settings
from inkcraft.core.db import Database
from inkcraft.core.drawings import DrawingStore
from inkcraft.core.document_history import DocumentAction, DocumentHistory
from inkcraft.core.events import EventBus
from inkcraft.core.files import write_atomic
from inkcraft.core.layout_cleanup import LayoutCleanup
from inkcraft.core.logfile import RunLog
from inkcraft.core.page_export import PageExporter
from inkcraft.core.presets import PresetStore
from inkcraft.core.tasks import TaskManager
from inkcraft.core.write_queue import next_after
from inkcraft.docparse.docir import DocIR
from inkcraft.gcode.compiler import (
    CompiledGcode,
    compile_page_gcode,
    page_stroke_pens,
    select_strokes,
)
from inkcraft.gcode.pens import layout_pens, nib_shifts, pen_info
from inkcraft.grbl.controller import MachineController
from inkcraft.machine.alignment import PaperAlignment
from inkcraft.phone.service import PhoneAccess
from inkcraft.update.bundle import LAUNCHER_ENV
from inkcraft.update.service import UpdateService
from inkcraft.writers.autofill import AutofillPreviews
from inkcraft.writers.handwriting import HandwritingStore
from inkcraft.writers.registry import WriterRegistry
from inkcraft.writers.supplement import SupplementStore

logger = logging.getLogger(__name__)

T = TypeVar("T")

_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9_.-]{1,128}$")


def validate_safe_id(raw: str, label: str = "id") -> str:
    """Validate path-segment identifiers against traversal and malformed characters."""
    if not raw.strip(".") or ".." in raw or not _SAFE_ID_RE.fullmatch(raw):
        raise ApiError(400, "INVALID_ID", f"非法的 {label}: {raw}")
    return raw


class ApiError(Exception):
    """Structured API error rendered into Contract v1 error envelope."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details


class AppContext:
    """Lifecycle-managed singleton services attached to `app.state.ctx`."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.settings.ensure_dirs()
        self.event_bus = EventBus()
        self.run_log = RunLog(settings.logs_dir, self.event_bus)
        self.db = Database(settings.DB_PATH, settings.PROFILES_PATH)
        self.tasks = TaskManager(self.db, self.event_bus)
        self.presets = PresetStore(
            settings.ROOT_DIR / "config" / "presets",
            settings.DATA_DIR / "presets",
        )
        self.writers = WriterRegistry(
            settings.FONTS_DIR,
            on_change=self._on_writer_changed,
            on_update=self.announce_writer_update,
        )
        self.supplements = SupplementStore(settings.DATA_DIR / "font_builder", self.writers)
        self.handwriting = HandwritingStore(settings.DATA_DIR / "font_builder" / "handwriting")
        self.drawings = DrawingStore(settings.DATA_DIR / "drawings")
        self.autofill = AutofillPreviews(settings.DATA_DIR / "font_builder" / "autofill")
        self.machine = MachineController(
            self.event_bus,
            self.db,
            mock_speed_multiplier=settings.mock_speed_multiplier,
        )
        # Threads of its own: requests waiting for the machine (say, moves clicked while it is
        # homing) can fill the shared pool, and an E-Stop must never queue behind them.
        self._estop_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="estop")
        # Requests that take long but do not involve the machine run here, one at a time: on the
        # event loop they would hold up everything else, the E-Stop request included. A single
        # thread because PyMuPDF is not thread-safe.
        self._slow_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="slow-request")
        # Reading and changing documents. Apart from the slow requests, so that editing goes on while
        # a formula is recognized; a single thread, so that two edits never overwrite each other.
        self._document_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="document")
        # Parsing runs in the background: a document deleted meanwhile must not come back.
        self.import_lock = threading.Lock()
        self.page_exporter = PageExporter()
        self.updates = UpdateService(
            root_dir=settings.ROOT_DIR,
            data_dir=settings.DATA_DIR,
            db_path=settings.DB_PATH,
            event_bus=self.event_bus,
            is_writing=self.machine.is_busy_with_job,
            has_launcher=bool(os.environ.get(LAUNCHER_ENV)),
        )
        self.machine.next_in_queue = partial(next_after, self.db)
        self.layout_cleanup = LayoutCleanup(
            db=self.db,
            layouts_dir=settings.layouts_dir,
            data_dir=settings.DATA_DIR,
            is_writing=self.machine.is_busy_with_job,
            is_offered=lambda layout_id: (self.handoff or {}).get("layout_id") == layout_id,
            can_be_made_again=self._can_make_layout_again,
        )
        # Two tabs starting the next item of the writing queue must not both get to do it.
        self.queue_lock = asyncio.Lock()
        self.ai = AiWritingService(settings.DATA_DIR)
        # Layout an AI assistant offered to the workbench; not worth keeping across restarts.
        self.handoff: dict[str, Any] | None = None
        self.phone = PhoneAccess(self)

    async def estop(self) -> dict[str, Any]:
        """Stop the machine without waiting for any other request."""
        return await asyncio.get_running_loop().run_in_executor(self._estop_pool, self.machine.estop)

    async def cancel_jog(self) -> dict[str, Any]:
        """Stop a jog, likewise without waiting: this only writes one real-time byte."""
        return await asyncio.get_running_loop().run_in_executor(self._estop_pool, self.machine.jog_cancel)

    async def run_slow(self, fn: Callable[..., T], *args: Any, **kwargs: Any) -> T:
        """Run blocking work of a request without holding up the event loop."""
        return await asyncio.get_running_loop().run_in_executor(
            self._slow_pool, partial(fn, *args, **kwargs)
        )

    async def run_document(self, fn: Callable[..., T], *args: Any) -> T:
        """Read or change a document without holding up the event loop, in the order of arrival."""
        return await asyncio.get_running_loop().run_in_executor(self._document_pool, fn, *args)

    def set_handoff(self, handoff: dict[str, Any] | None) -> None:
        self.handoff = handoff
        self.event_bus.publish("layout.handoff", {"handoff": handoff})

    def _on_writer_changed(self, writer_id: str | None) -> None:
        if writer_id:
            self.event_bus.publish("writer.changed", {"writer_id": writer_id})

    def announce_writer_update(self, writer_id: str) -> None:
        """Tell the workbench that the glyphs of a writer changed, not just which writer is active."""
        self.event_bus.publish("writer.changed", {"writer_id": writer_id, "content_changed": True})

    def startup(self) -> None:
        self.run_log.start()
        self.db.close_old_tasks()
        self.writers.start_watching()
        self.seed_demo_document()
        self.layout_cleanup.start()
        if self.settings.update_check_enabled:
            self.updates.start()

    def shutdown(self) -> None:
        self.phone.close()
        self.updates.stop()
        self.layout_cleanup.stop()
        try:
            self.machine.disconnect()
        except Exception:
            pass
        self._estop_pool.shutdown(wait=False)
        self._slow_pool.shutdown(wait=False, cancel_futures=True)
        self._document_pool.shutdown()  # an edit that was accepted is still written
        try:
            self.tasks.shutdown()
        except Exception:
            pass
        self.page_exporter.close()
        try:
            self.writers.close()
        except Exception:
            pass
        try:
            self.db.close()
        except Exception:
            pass
        self.run_log.stop()

    # ------------------------------------------------------------------
    # Document Storage Helpers
    # ------------------------------------------------------------------

    def doc_dir(self, doc_id: str) -> Path:
        safe_id = validate_safe_id(doc_id, "doc_id")
        base = self.settings.documents_dir.resolve()
        target = (base / safe_id).resolve()
        if not target.is_relative_to(base):
            raise ApiError(400, "INVALID_ID", f"非法的 doc_id 路径: {doc_id}")
        return target

    def save_docir(self, doc: DocIR, *, status: str = "ready") -> None:
        ddir = self.doc_dir(doc.doc_id)
        ddir.mkdir(parents=True, exist_ok=True)
        write_atomic(ddir / "docir.json", doc.model_dump_json(indent=2).encode("utf-8"))
        pages_meta: list[dict[str, Any]] = []
        for p in doc.pages:
            entry: dict[str, Any] = {
                "page_index": p.page_index,
                "width_mm": p.width_mm,
                "height_mm": p.height_mm,
            }
            if p.image is not None:
                entry["image"] = p.image
            pages_meta.append(entry)
        self.db.upsert_document(
            doc_id=doc.doc_id,
            filename=doc.source.filename,
            file_type=doc.source.type,
            sha256=doc.source.sha256,
            page_count=len(doc.pages),
            status=status,
            meta={
                "source": doc.source.model_dump(),
                "pages": pages_meta,
            },
        )

    def finish_import(self, doc: DocIR) -> bool:
        """Store a manuscript parsed in the background; False if it was deleted in the meantime."""
        with self.import_lock:
            row = self.db.get_document(doc.doc_id)
            if row is None:
                # The parser may have written files after the folder was deleted
                shutil.rmtree(self.doc_dir(doc.doc_id), ignore_errors=True)
                return False
            doc.source.filename = row["filename"]  # it may have been renamed, too
            self.save_docir(doc)
            return True

    def fail_import(self, doc_id: str) -> None:
        with self.import_lock:
            row = self.db.get_document(doc_id)
            if row is None:
                shutil.rmtree(self.doc_dir(doc_id), ignore_errors=True)
                return
            self.db.upsert_document(
                doc_id=doc_id,
                filename=row["filename"],
                file_type=row["file_type"],
                sha256=row["sha256"],
                page_count=0,
                status="failed",
            )

    def document_history(self, doc_id: str) -> DocumentHistory:
        return DocumentHistory(self.doc_dir(doc_id))

    def save_edit(self, doc: DocIR, action: DocumentAction) -> None:
        """Store a changed manuscript as a new version, so that the change can be undone."""
        history = self.document_history(doc.doc_id)
        before = self.load_docir(doc.doc_id)
        index = history.record(before, doc, action) if before is not None else None
        self.save_docir(doc)
        if index is not None:
            history.commit(index)

    def load_docir(self, doc_id: str) -> DocIR | None:
        path = self.doc_dir(doc_id) / "docir.json"
        if not path.is_file():
            return None
        return DocIR.model_validate_json(path.read_text(encoding="utf-8"))

    def seed_demo_document(self) -> None:
        """Auto-seed the built-in 2-page rich demo document `doc_demo` if missing."""
        demo_id = "doc_demo"
        if (self.doc_dir(demo_id) / "docir.json").is_file() and self.db.get_document(demo_id):
            return
        try:
            from inkcraft.docparse.service import build_demo_docir

            demo = build_demo_docir(demo_id)
            self.save_docir(demo, status="ready")
            logger.info("Seeded built-in demo document '%s' (%d pages)", demo_id, len(demo.pages))
        except Exception as exc:
            logger.warning("Could not seed demo document '%s': %s", demo_id, exc)

    # ------------------------------------------------------------------
    # Layout Storage & Compilation Helpers
    # ------------------------------------------------------------------

    def layout_dir(self, layout_id: str) -> Path:
        safe_id = validate_safe_id(layout_id, "layout_id")
        base = self.settings.layouts_dir.resolve()
        target = (base / safe_id).resolve()
        if not target.is_relative_to(base):
            raise ApiError(400, "INVALID_ID", f"非法的 layout_id 路径: {layout_id}")
        return target

    def use_layout(self, layout_id: str) -> None:
        """Call before reading a stored layout: keeps it from being cleaned up, or says that it was."""
        if not self.db.use_layout(layout_id):
            raise ApiError(410, "LAYOUT_CLEANED", "这份排版很久没用，文件已清理，请重新排版")

    def _can_make_layout_again(self, row: dict[str, Any]) -> bool:
        from inkcraft.api.job_history import can_make_again

        return can_make_again(self, row)

    @staticmethod
    def compute_layout_cache_key(
        doc_id: str,
        doc_sha: str,
        writer_id: str,
        writer_sha: str,
        config: LayoutConfig,
        extra_writer_shas: dict[str, str] | None = None,
    ) -> str:
        payload: dict[str, Any] = {
            "doc_id": doc_id,
            "doc_sha": doc_sha,
            "writer_id": writer_id,
            "writer_sha": writer_sha,
            "config": config.model_dump(mode="json"),
            # Raise when stored pages gain something that older ones lack. 2: StrokeItem.flipped
            "pages": 2,
        }
        if extra_writer_shas:
            payload["extra_writer_shas"] = dict(sorted(extra_writer_shas.items()))
        raw = json.dumps(
            payload,
            sort_keys=True,
            ensure_ascii=False,
        )
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]

    def layout_cache_key_for(
        self, doc_id: str, doc_sha: str, reader: HwFontReader | None, config: LayoutConfig
    ) -> str:
        """Cache key of composing ``config`` with the writer files installed right now."""
        rules = config.page_rules
        overrides = [
            rules.uniform,
            rules.first_page,
            rules.rest_pages,
            rules.odd_pages,
            rules.even_pages,
            *rules.custom_pages.values(),
            *(region for region in config.regions if region.enabled),
        ]
        extra_writer_shas: dict[str, str] = {}
        used = {item.writer_id for item in overrides if item.writer_id}
        used |= {entry.writer_id for entry in config.writer_mix if entry.weight > 0}
        for wid in sorted(used):
            extra_reader = self.writers.get(wid)
            if extra_reader is not None:
                extra_writer_shas[wid] = extra_reader.meta.content_sha256
        return self.compute_layout_cache_key(
            doc_id,
            doc_sha,
            reader.meta.writer_id if reader is not None else "builtin",
            reader.meta.content_sha256 if reader is not None else "builtin",
            config,
            extra_writer_shas=extra_writer_shas or None,
        )

    @staticmethod
    def batch_cache_key(
        template_key: str, source_name: str, columns: dict[str, str], records: list[BatchRecordInput]
    ) -> str:
        """Cache key of filling the layout with ``template_key`` in from a name list."""
        payload = [
            template_key,
            source_name,
            columns,
            [record.model_dump(include={"row", "label", "texts"}) for record in records],
        ]
        raw = json.dumps(payload, sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]

    def save_layout_pages(
        self,
        *,
        layout_id: str,
        doc_id: str,
        writer_id: str,
        cache_key: str,
        config: LayoutConfig,
        pages: list[ComposedPage],
        batch: BatchInfo | None = None,
        on_page: Callable[[int, int], None] | None = None,
    ) -> dict[str, Any]:
        """``on_page`` hears how many of the pages are ready, and may raise to give the layout up."""
        ldir = self.layout_dir(layout_id)
        pdir = ldir / "pages"
        pdir.mkdir(parents=True, exist_ok=True)

        active_profile = (
            self.machine.base_profile
            if self.machine.machine_state.value != "DISCONNECTED"
            else self.get_active_profile()
        )
        try:
            summaries = self.page_exporter.export(
                pdir, layout_id, pages, config.optimize, active_profile, on_page=on_page
            )
        except BaseException:
            shutil.rmtree(ldir, ignore_errors=True)  # without a record, cleaning up would never find it
            raise

        config_dict = config.model_dump(mode="json")
        (ldir / "meta.json").write_text(
            json.dumps(
                {
                    "layout_id": layout_id,
                    "doc_id": doc_id,
                    "writer_id": writer_id,
                    "page_count": len(summaries),
                    "config": config_dict,
                    "pages": summaries,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )

        self.db.save_layout(
            layout_id=layout_id,
            doc_id=doc_id,
            writer_id=writer_id,
            cache_key=cache_key,
            config_dict=config_dict,
            page_count=len(summaries),
            summary_pages=summaries,
            batch=batch.model_dump(mode="json") if batch is not None else None,
        )
        return {
            "layout_id": layout_id,
            "doc_id": doc_id,
            "writer_id": writer_id,
            "page_count": len(summaries),
            "config": config_dict,
            "pages": summaries,
        }

    def load_composed_page(self, layout_id: str, page_index: int) -> ComposedPage | None:
        self.use_layout(layout_id)
        path = self.layout_dir(layout_id) / "pages" / f"{page_index}.page.json"
        if not path.is_file():
            return None
        return ComposedPage.model_validate_json(path.read_text(encoding="utf-8"))

    def nib_compensation(
        self,
        layout: dict[str, Any] | None,
        page_index: int,
        stroke_index: int,
        profile: MachineProfile,
        *,
        machine: MachineController | None = None,
        auto_zero: bool = False,
        selection: list[int] | None = None,
    ) -> tuple[str | None, dict[int, tuple[float, float]]]:
        """Pen the zero belongs to and the shift of every pen, for writing from this stroke on.

        ``machine`` knows the pen of an earlier zero; without it the first pen counts.
        """
        pens = layout_pens(layout["config"]) if layout else []
        if layout is None or not pens:
            return None, {}
        page = self.load_composed_page(layout["layout_id"], page_index)
        stroke_pens = page_stroke_pens(select_strokes(page, selection)) if page is not None else []
        if not stroke_pens:
            return None, {}
        first = pen_info(pens, stroke_pens[min(stroke_index, len(stroke_pens) - 1)])
        zero_pen = first["pen_id"] if first is not None else None
        if machine is not None:
            zero_pen = machine.zero_pen_id(zero_pen, auto_zero=auto_zero)
        return zero_pen, nib_shifts(profile, pens, zero_pen)

    def compile_layout_page(
        self,
        layout_id: str,
        page_index: int,
        profile: MachineProfile,
        *,
        validate_bounds: bool = True,
        alignment: PaperAlignment | None = None,
        pen_shifts: dict[int, tuple[float, float]] | None = None,
        selection: list[int] | None = None,
    ) -> CompiledGcode:
        page = self.load_composed_page(layout_id, page_index)
        if page is None:
            raise ApiError(
                404,
                "PAGE_NOT_FOUND",
                f"Layout '{layout_id}' page {page_index} not found",
            )
        compiled = compile_page_gcode(
            select_strokes(page, selection),
            profile,
            validate_bounds=validate_bounds,
            alignment=alignment,
            pen_shifts=pen_shifts,
        )
        if selection is not None:
            return compiled  # The files below describe the whole page.
        pdir = self.layout_dir(layout_id) / "pages"
        pdir.mkdir(parents=True, exist_ok=True)
        (pdir / f"{page_index}.gcode").write_text(compiled.to_text(), encoding="utf-8")
        (pdir / f"{page_index}.lmap").write_text(
            json.dumps(
                {
                    "profile_id": profile.profile_id,
                    "line_to_stroke": compiled.line_to_stroke,
                    "stroke_to_line": compiled.stroke_to_line,
                    "est_s": compiled.est_s,
                    "draw_mm": compiled.draw_mm,
                    "travel_mm": compiled.travel_mm,
                }
            ),
            encoding="utf-8",
        )
        return compiled

    def get_active_profile(self) -> MachineProfile:
        active_id, profiles = self.db.list_profiles()
        if active_id:
            for p in profiles:
                if p.profile_id == active_id:
                    return p
        return profiles[0] if profiles else MachineProfile()
