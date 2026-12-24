"""Undoing edits of a manuscript and returning to earlier versions of it."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, Request

from inkcraft.api.responses import (
    DocumentRestoreResponse,
    DocumentVersionResponse,
    DocumentVersionsResponse,
)
from inkcraft.api.routes.documents import on_document_thread
from inkcraft.api.state import ApiError, AppContext
from inkcraft.core.document_history import DocumentHistory, VersionNotFound, diff_markdown
from inkcraft.docparse.docir import DocIR
from inkcraft.docparse.markdown_codec import compute_docir_sha256, docir_to_markdown

router = APIRouter()


def _load(ctx: AppContext, doc_id: str) -> DocIR:
    doc = ctx.load_docir(doc_id)
    if doc is None:
        raise ApiError(404, "DOCUMENT_NOT_FOUND", f"文档不存在或尚未解析完成: {doc_id}")
    return doc


def _version_gone() -> ApiError:
    return ApiError(404, "VERSION_NOT_FOUND", "这个历史版本已不存在或无法读取，当前文稿没有改动")


def _travel(
    ctx: AppContext, doc_id: str, step: Callable[[DocumentHistory, DocIR], tuple[Any, DocIR] | None]
) -> dict[str, Any]:
    """Replace the manuscript by the version that ``step`` finds."""
    now = _load(ctx, doc_id)
    history = ctx.document_history(doc_id)
    try:
        found = step(history, now)
    except VersionNotFound as exc:
        raise _version_gone() from exc
    doc = now
    if found is not None:
        index, doc = found
        doc.source = now.source  # keeps a name given since
        doc.source.sha256 = compute_docir_sha256(doc)
        ctx.save_docir(doc)
        history.commit(index)
    return {
        "doc_id": doc_id,
        "sha256": doc.source.sha256,
        "markdown": docir_to_markdown(doc),
        "blocks": [b.model_dump() for b in doc.blocks],
        "changed": found is not None,
    }


@router.get("/documents/{doc_id}/versions", responses={200: {"model": DocumentVersionsResponse}})
@on_document_thread()
def list_versions(doc_id: str, request: Request) -> dict[str, Any]:
    ctx: AppContext = request.app.state.ctx
    _load(ctx, doc_id)
    return {"doc_id": doc_id, **ctx.document_history(doc_id).overview().model_dump()}


@router.get("/documents/{doc_id}/versions/{version_id}", responses={200: {"model": DocumentVersionResponse}})
@on_document_thread()
def get_version(doc_id: str, version_id: str, request: Request) -> dict[str, Any]:
    """A version, compared with the present text."""
    ctx: AppContext = request.app.state.ctx
    now = _load(ctx, doc_id)
    history = ctx.document_history(doc_id)
    try:
        doc = history.load(version_id)
    except VersionNotFound as exc:
        raise _version_gone() from exc
    version = next(v for v in history.overview().versions if v.version_id == version_id)
    parts = diff_markdown(docir_to_markdown(now), docir_to_markdown(doc))
    return {"doc_id": doc_id, **version.model_dump(), "diff": [p.model_dump() for p in parts]}


@router.post("/documents/{doc_id}/undo", responses={200: {"model": DocumentRestoreResponse}})
@on_document_thread()
def undo_edit(doc_id: str, request: Request) -> dict[str, Any]:
    return _travel(request.app.state.ctx, doc_id, lambda history, now: history.undo(now))


@router.post("/documents/{doc_id}/redo", responses={200: {"model": DocumentRestoreResponse}})
@on_document_thread()
def redo_edit(doc_id: str, request: Request) -> dict[str, Any]:
    return _travel(request.app.state.ctx, doc_id, lambda history, now: history.redo(now))


@router.post(
    "/documents/{doc_id}/versions/{version_id}/restore", responses={200: {"model": DocumentRestoreResponse}}
)
@on_document_thread()
def restore_version(doc_id: str, version_id: str, request: Request) -> dict[str, Any]:
    """Bring a version back. The present state stays in the list, and this can be undone."""
    return _travel(request.app.state.ctx, doc_id, lambda history, now: history.restore(now, version_id))
