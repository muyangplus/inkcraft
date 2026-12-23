"""Export, preview and import of the settings backup."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
import logging
from typing import Any, TypeVar

from fastapi import APIRouter, Request

from inkcraft.api.responses import BackupImportResponse, BackupPreviewResponse, SettingsBackupResponse
from inkcraft.api.routes.backgrounds import background_ids
from inkcraft.api.routes.machine import apply_saved_profile
from inkcraft.api.schemas import (
    BackupExportRequest,
    BackupImportRequest,
    BackupPreviewRequest,
    MachineState,
)
from inkcraft.api.state import ApiError, AppContext
from inkcraft.core.backup import (
    BackupError,
    ImportPlan,
    build_backup,
    parse_backup,
    plan_import,
    resolve_import,
)
from inkcraft.grbl.controller_types import MachineStateError

logger = logging.getLogger(__name__)

router = APIRouter()

T = TypeVar("T")


async def _run(fn: Callable[[], T]) -> T:
    try:
        return await asyncio.to_thread(fn)
    except BackupError as exc:
        raise ApiError(422, exc.code, str(exc)) from exc


def _stored(ctx: AppContext, body: BackupPreviewRequest) -> dict[str, Any]:
    return {
        "profiles": ctx.db.list_profiles()[1],
        "presets": ctx.presets.list_user(),
        "templates": body.custom_presets,
    }


def _plan(ctx: AppContext, body: BackupPreviewRequest, stored: dict[str, Any]) -> ImportPlan:
    return plan_import(
        parse_backup(body.content),
        **stored,
        writer_ids={w.writer_id for w in ctx.writers.list_writers()},
        background_ids=background_ids(ctx),
    )


def _can_change_active(ctx: AppContext) -> bool:
    return ctx.machine.machine_state in (MachineState.DISCONNECTED, MachineState.ERROR)


@router.post("/settings/backup/export", responses={200: {"model": SettingsBackupResponse}})
async def export_backup(body: BackupExportRequest, request: Request) -> dict[str, Any]:
    """Build the backup file. The browser sends the part that only it has."""
    ctx: AppContext = request.app.state.ctx

    def run() -> dict[str, Any]:
        active_id, profiles = ctx.db.list_profiles()
        backup = build_backup(
            profiles=profiles,
            active_profile_id=active_id,
            presets=ctx.presets.list_user(),
            templates=body.custom_presets,
            preferences=body.preferences,
            auto_clean_layouts=ctx.layout_cleanup.enabled,
        )
        return {"backup": backup.model_dump(mode="json")}

    return await _run(run)


@router.post("/settings/backup/preview", responses={200: {"model": BackupPreviewResponse}})
async def preview_backup(body: BackupPreviewRequest, request: Request) -> dict[str, Any]:
    """Check a backup file and tell what importing it would do. Changes nothing."""
    ctx: AppContext = request.app.state.ctx

    def run() -> dict[str, Any]:
        plan = _plan(ctx, body, _stored(ctx, body))
        active_key = f"profile:{plan.backup.active_profile_id}"
        active = next((i for i in plan.items if i.key == active_key), None)
        if active is not None and active.status == "same":
            # Nothing to offer when that profile is the active one here already
            if active.incoming.profile_id == ctx.db.list_profiles()[0]:
                active = None
        auto_clean = plan.backup.auto_clean_layouts
        return {
            "app_version": plan.backup.app_version,
            "created_at": plan.backup.created_at,
            "items": [
                {
                    "key": i.key,
                    "kind": i.kind,
                    "name": i.incoming.name,
                    "status": i.status,
                    "existing_name": i.existing_name,
                    "changes": i.changes,
                    "notes": i.notes,
                }
                for i in plan.items
            ],
            "preferences": plan.backup.preferences,
            "ignored": plan.ignored,
            "active_profile": {"key": active.key, "name": active.incoming.name}
            if active is not None and _can_change_active(ctx)
            else None,
            "auto_clean_layouts": auto_clean if auto_clean != ctx.layout_cleanup.enabled else None,
            "blocked": ctx.machine.profile_change_blocked(),
        }

    return await _run(run)


@router.post("/settings/backup/import", responses={200: {"model": BackupImportResponse}})
async def import_backup(body: BackupImportRequest, request: Request) -> dict[str, Any]:
    """Store everything the user agreed to, or nothing. Never connects or moves the machine."""
    ctx: AppContext = request.app.state.ctx

    def run() -> dict[str, Any]:
        with ctx.machine.profile_change():
            stored = _stored(ctx, body)
            plan = _plan(ctx, body, stored)
            result = resolve_import(plan, body.choices, **stored)
            auto_clean = plan.backup.auto_clean_layouts if body.use_auto_clean_layouts else None
            use_active = body.use_active_profile and _can_change_active(ctx)
            # The files go back if the database refuses; the database is only committed at the end
            with ctx.presets.replacing(result.presets), ctx.layout_cleanup.switching(auto_clean):
                ctx.db.upsert_profiles(
                    result.profiles,
                    active_profile_id=result.active_profile_id if use_active else None,
                )
            for profile in result.profiles:
                apply_saved_profile(ctx, profile)
        return {
            "created": result.created,
            "overwritten": result.overwritten,
            "skipped": result.skipped,
            "custom_presets": result.templates,
        }

    try:
        return await _run(run)
    except (ApiError, MachineStateError):
        raise
    except Exception as exc:
        logger.exception("Importing a settings backup failed")
        raise ApiError(500, "BACKUP_IMPORT_FAILED", f"写入失败，设置保持导入前的样子：{exc}") from exc
