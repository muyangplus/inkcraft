"""What was written and when, and whether a past job can be set up again."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import ValidationError

from inkcraft.api.schemas import BatchInfo, JobState, LayoutConfig
from inkcraft.api.state import ApiError, AppContext
from inkcraft.layout.batch import record_number_at, record_title
from inkcraft.layout.compose.rules import resolve_page_rule
from inkcraft.layout.copybook import COPYBOOK_DOC_ID, copybook_cache_prefix

REGIONS_ONLY_DOC_ID = "__regions_only__"
REGIONS_ONLY_NAME = "自定义区域与字段"
# Layouts that belong to no document, and what the history calls them
STANDALONE_NAMES = {REGIONS_ONLY_DOC_ID: REGIONS_ONLY_NAME, COPYBOOK_DOC_ID: "字帖"}
REGIONS_ONLY_SHA = "regions_only_v1"
BUILTIN_WRITER_ID = "builtin"
BUILTIN_WRITER_NAME = "内置单线字形"

_END_REASONS = (
    ("Emergency stop", "急停"),
    ("Disconnected", "断开了写字机"),
    ("Serial disconnected", "串口连接中断"),
    ("GRBL", "写字机报警"),
    ("G92 auto-zero failed", "自动置零失败"),
    ("Recovery approach failed", "移到断点时出错"),
)


def record_names(ctx: AppContext, layout: dict[str, Any] | None) -> dict[str, str | None]:
    """Names to store with a new job: the document or the writer may be deleted later."""
    if layout is None:
        return {}
    doc = ctx.db.get_document(layout["doc_id"])
    batch = BatchInfo.model_validate(layout["batch"]) if layout["batch"] else None
    return {
        "document_name": job_name(doc["filename"] if doc else None, batch),
        "writer_name": _name_of_writer(ctx, layout["writer_id"]),
    }


def job_name(document_name: str | None, batch: BatchInfo | None) -> str | None:
    """A form filled in from a name list goes by the list; without a document there is nothing else."""
    if batch is None:
        return document_name
    return f"{document_name} · {batch.source_name}" if document_name else batch.source_name


def list_history(ctx: AppContext, *, limit: int, offset: int) -> dict[str, Any]:
    active = ctx.machine.get_active_job_snapshot() if ctx.machine.is_busy_with_job() else None
    active_id = active["job_id"] if active else None
    rows, total = ctx.db.list_job_history(limit=limit, offset=offset)
    return {"jobs": [_history_item(ctx, row, active_id) for row in rows], "total": total}


def _history_item(ctx: AppContext, row: dict[str, Any], active_id: str | None) -> dict[str, Any]:
    status = _status(row, active_id)
    pages: list[int] = row["page_indices"]
    pages_done, stopped_at = _reached(row, pages)
    if status == "completed":
        pages_done, stopped_at = len(pages), None
    elif status == "active":
        stopped_at = None
    ended_at = None if status == "active" else row["updated_at"]
    batch = BatchInfo.model_validate(row["batch"]) if row["batch"] else None
    return {
        "job_id": row["job_id"],
        "status": status,
        "end_reason": _end_reason(status, row["error_message"]),
        "document_name": _document_name(row),
        "writer_name": _writer_name(ctx, row),
        "page_indices": pages,
        "duplex": bool(row["duplex"]),
        "partial": row["selection"] is not None,
        "layout_page_count": row["layout_page_count"],
        "pages_done": pages_done,
        "batch": _batch_progress(batch, pages, pages_done) if batch else None,
        "stopped_at": stopped_at,
        "started_at": row["created_at"],
        "ended_at": ended_at,
        "duration_s": _seconds_between(row["created_at"], ended_at) if ended_at else None,
        "recovered_from": row["recovered_from"],
        "continued_by": row["continued_by"],
        "rewrite_blocker": _blocker(ctx, row, pages),
    }


def prepare_rewrite(ctx: AppContext, job_id: str) -> dict[str, Any]:
    """Everything the workbench needs to show a past job again. Reads only; never moves the machine."""
    row = ctx.db.get_job_history_row(job_id)
    if row is None:
        raise ApiError(404, "JOB_NOT_FOUND", f"书写任务不存在: {job_id}")
    # A continuation holds only the pages that were left; writing it again means all of them.
    seen = {job_id}
    while (parent_id := row["recovered_from"]) and parent_id not in seen:
        parent = ctx.db.get_job_history_row(parent_id)
        if parent is None:
            break
        seen.add(parent_id)
        row = parent

    pages: list[int] = row["page_indices"]
    blocker = _blocker(ctx, row, pages)
    if blocker is not None:
        raise ApiError(409, "REWRITE_UNAVAILABLE", blocker)
    doc_id = row["doc_id"]
    return {
        "job_id": job_id,
        "layout_id": row["layout_id"],
        "doc_id": None if doc_id in STANDALONE_NAMES else doc_id,
        "document_name": _document_name(row),
        "page_indices": pages,
        "duplex": bool(row["duplex"]),
        "selection": row["selection"],
        "source_changed": _source_changed(ctx, row),
    }


def _status(row: dict[str, Any], active_id: str | None) -> str:
    if row["job_id"] == active_id:
        return "active"
    state = row["job_state"]
    if state in (JobState.COMPLETED.value, JobState.ABORTED.value, JobState.FAILED.value):
        return str(state).lower()
    # Still "writing" on record, but nothing is: the program or the computer went down.
    return "interrupted"


def _end_reason(status: str, error: str | None) -> str | None:
    if status == "interrupted":
        return "程序退出或断电"
    if status == "aborted" and not error:
        return "手动中止"
    if status in ("aborted", "failed") and error:
        return next((label for prefix, label in _END_REASONS if error.startswith(prefix)), error)
    return None


def _reached(row: dict[str, Any], pages: list[int]) -> tuple[int, dict[str, Any] | None]:
    """Pages finished and the stroke where writing stopped, from the last breakpoint."""
    page_index, stroke_index = row["checkpoint_page"], row["checkpoint_stroke"]
    if page_index is None or page_index not in pages:
        return 0, None
    position = pages.index(page_index)
    progress = row["progress"] or {}
    total = progress.get("stroke_total") if progress.get("page_index") == page_index else None
    if total is not None and stroke_index >= total:
        return position + 1, None
    return position, {"page_index": page_index, "stroke_index": stroke_index, "stroke_total": total}


def _batch_progress(batch: BatchInfo, pages: list[int], pages_done: int) -> dict[str, Any]:
    left = {record_number_at(batch, page) for page in pages[pages_done:]}
    return {
        "source_name": batch.source_name,
        "record_count": len({record_number_at(batch, page) for page in pages}),
        "records_done": len({record_number_at(batch, page) for page in pages[:pages_done]} - left),
        "next_record": record_title(batch, pages[pages_done]) if pages_done < len(pages) else None,
    }


def _document_name(row: dict[str, Any]) -> str | None:
    if row["doc_id"] in STANDALONE_NAMES:
        return row["document_name"] or STANDALONE_NAMES[row["doc_id"]]
    # The name at the time; older records have only the document's present one, if it still exists.
    return row["document_name"] or row["current_document_name"]


def _writer_name(ctx: AppContext, row: dict[str, Any]) -> str | None:
    return row["writer_name"] or _name_of_writer(ctx, row["writer_id"])


def _name_of_writer(ctx: AppContext, writer_id: str | None) -> str | None:
    if writer_id is None:
        return None
    if writer_id == BUILTIN_WRITER_ID:
        return BUILTIN_WRITER_NAME
    reader = ctx.writers.get(writer_id)
    return reader.meta.writer_name if reader is not None else None


def _blocker(ctx: AppContext, row: dict[str, Any], pages: list[int]) -> str | None:
    """Why this job cannot be set up again, or None. Never falls back to other content."""
    if row["doc_id"] is None or any(
        not (ctx.layout_dir(row["layout_id"]) / "pages" / f"{idx}.page.json").is_file() for idx in pages
    ):
        return "当时的排版数据已不存在，无法重写"
    doc_id = row["doc_id"]
    if doc_id not in STANDALONE_NAMES and (
        row["current_document_name"] is None or not (ctx.doc_dir(doc_id) / "docir.json").is_file()
    ):
        name = _document_name(row)
        return f"原文稿{f'「{name}」' if name else ''}已删除，无法重写"
    config = _config_of(row)
    if config is None:
        return "当时的排版设置与现在的版本不兼容，无法重写"
    def missing(writer_id: str) -> bool:
        return writer_id != BUILTIN_WRITER_ID and ctx.writers.get(writer_id) is None

    if missing(row["writer_id"]):
        name = row["writer_name"]
        return f"当时使用的笔迹字库{f'「{name}」' if name else ''}已不存在，无法重写"
    lost = sum(missing(wid) for wid in _other_writer_ids(config, pages))
    if lost:
        return f"当时混用或分区使用的笔迹字库有 {lost} 套已不存在，无法重写"
    return None


def can_make_again(ctx: AppContext, row: dict[str, Any]) -> bool:
    """Whether composing the document and settings of a row of ``layouts`` is still possible."""
    if row["doc_id"] in STANDALONE_NAMES and row["doc_id"] != REGIONS_ONLY_DOC_ID:
        return False  # copybooks: the settings alone do not say what was in them
    if row["batch_json"]:
        return False  # filled in from a name list, which the document and settings do not contain
    if row["writer_id"] == BUILTIN_WRITER_ID and ctx.writers.active_writer_id is not None:
        return False  # built-in glyphs are used only while no writer is installed
    source = {**row, "layout_config_json": row["config_json"], "document_name": None, "writer_name": None}
    config = _config_of(source)
    drawings = [r.drawing_id for r in config.regions if r.writes_something and r.drawing_id] if config else []
    if any(ctx.drawings.get(drawing_id) is None for drawing_id in drawings):
        return False
    return _blocker(ctx, source, list(range(row["page_count"]))) is None


def _config_of(row: dict[str, Any]) -> LayoutConfig | None:
    try:
        return LayoutConfig.model_validate_json(row["layout_config_json"])
    except ValidationError:
        return None


def _other_writer_ids(config: LayoutConfig, pages: list[int]) -> set[str]:
    """Writers used besides the layout's own: page rules, regions, and the mix."""
    used = {resolve_page_rule(idx, config).writer_id for idx in pages}
    used |= {region.writer_id for region in config.regions if region.enabled}
    used |= {entry.writer_id for entry in config.writer_mix if entry.weight > 0}
    return {wid for wid in used if wid}


def _source_changed(ctx: AppContext, row: dict[str, Any]) -> bool:
    """Whether composing the same document and settings now would no longer give the stored layout."""
    doc_id, writer_id = row["doc_id"], row["writer_id"]
    config = _config_of(row)
    if doc_id == COPYBOOK_DOC_ID:
        # Its text and settings are not kept; only the font can have changed
        reader = ctx.writers.get(writer_id)
        return reader is None or not row["cache_key"].startswith(copybook_cache_prefix(reader))
    if doc_id == REGIONS_ONLY_DOC_ID:
        doc_sha = REGIONS_ONLY_SHA
    else:
        doc = ctx.db.get_document(doc_id)
        doc_sha = doc["sha256"] if doc else None
    if doc_sha is None or config is None:
        return True
    # Built-in glyphs are used only while no writer is installed.
    reader = ctx.writers.get(None if writer_id == BUILTIN_WRITER_ID else writer_id)
    key = ctx.layout_cache_key_for(doc_id, doc_sha, reader, config)
    if row["batch"]:
        batch = BatchInfo.model_validate(row["batch"])
        key = ctx.batch_cache_key(key, batch.source_name, batch.columns, list(batch.records))
    return key != row["cache_key"]


def _seconds_between(start: str, end: str) -> int:
    return max(0, round((datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds()))
