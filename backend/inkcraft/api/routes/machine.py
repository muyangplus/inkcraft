"""GRBL machine connection, profiles, jogging, zeroing, pen test, framing, unlock, and E-Stop routes."""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, Request

from inkcraft.api.responses import (
    FrameCheckResponse,
    GrblSettingsResponse,
    GrblSettingsWriteResponse,
    HomeResponse,
    JogResponse,
    MachineConnectResponse,
    MachineProfileResponse,
    MachineProfilesResponse,
    MachineStateResponse,
    MachineStatusResponse,
    MacroRunResponse,
    MoveToResponse,
    MoveToStartResponse,
    PenResponse,
    RawCommandResponse,
    SerialPortsResponse,
    ZeroResponse,
)
from inkcraft.api.routes.jobs import require_same_placement
from inkcraft.api.schemas import (
    FrameCheckRequest,
    GrblSettingsWriteRequest,
    JogRequest,
    MachineConnectRequest,
    MachineProfile,
    MoveToRequest,
    MoveToStartRequest,
    PenRequest,
    RawCommandRequest,
    ZeroRequest,
)
from inkcraft.api.state import ApiError, AppContext
from inkcraft.grbl.controller_types import MachineStateError
from inkcraft.machine.grbl_settings import GRBL_SETTING_NAMES, check_settings
from inkcraft.machine.ports import is_auto_port

router = APIRouter()


@router.get("/machine/ports", responses={200: {"model": SerialPortsResponse}})
async def list_machine_ports(request: Request) -> dict[str, Any]:
    ctx: AppContext = request.app.state.ctx
    return {"ports": await asyncio.to_thread(ctx.machine.list_ports)}


@router.get("/machine/status", responses={200: {"model": MachineStatusResponse}})
async def get_machine_status(request: Request) -> dict[str, Any]:
    """One status snapshot, for clients that do not keep the telemetry WebSocket open."""
    ctx: AppContext = request.app.state.ctx
    return ctx.machine.get_status_snapshot()


@router.get("/machine/profiles", responses={200: {"model": MachineProfilesResponse}})
async def list_machine_profiles(request: Request) -> dict[str, Any]:
    ctx: AppContext = request.app.state.ctx
    active_id, profiles = ctx.db.list_profiles()
    return {
        "active_profile_id": active_id,
        "profiles": [p.model_dump() for p in profiles],
    }


@router.put("/machine/profiles/{profile_id}", responses={200: {"model": MachineProfileResponse}})
async def save_machine_profile(
    profile_id: str,
    body: MachineProfile,
    request: Request,
) -> dict[str, Any]:
    ctx: AppContext = request.app.state.ctx
    profile = body.model_copy(update={"profile_id": profile_id})
    saved = ctx.db.upsert_profile(profile)
    apply_saved_profile(ctx, saved)
    return {"profile": saved.model_dump()}


def apply_saved_profile(ctx: AppContext, saved: MachineProfile) -> None:
    """Let the connected machine use a profile that was just stored."""
    ctx.machine.update_active_profile(saved)

    if saved.pen.mode == "servo" and saved.pen.servo_up.strip().upper() != "M5":
        ctx.event_bus.publish(
            "alarm",
            {
                "code": "SERVO_FAILSAFE_WARN",
                "message": (
                    f"舵机抬笔指令当前为 '{saved.pen.servo_up}' 而非 M5："
                    "建议将硬件接线配置为 M5=抬笔 以保证急停/复位自动抬笔安全"
                ),
                "severity": "warn",
            },
        )


@router.post("/machine/connect", responses={200: {"model": MachineConnectResponse}})
async def connect_machine(
    body: MachineConnectRequest,
    request: Request,
) -> dict[str, Any]:
    ctx: AppContext = request.app.state.ctx
    profile = ctx.db.get_profile(body.profile_id)
    if profile is None:
        profile = ctx.get_active_profile()
    else:
        ctx.db.set_active_profile(profile.profile_id)

    port = body.port
    if is_auto_port(port) and not body.mock and not is_auto_port(profile.port):
        port = profile.port  # profile pinned to a specific port
    try:
        return await asyncio.to_thread(
            ctx.machine.connect,
            port,
            body.baud,
            profile,
            body.mock,
        )
    except MachineStateError:
        raise  # -> 409 INVALID_MACHINE_STATE
    except Exception as exc:
        raise ApiError(502, "CONNECT_FAILED", str(exc)) from exc


@router.post("/machine/disconnect", responses={200: {"model": MachineStateResponse}})
async def disconnect_machine(request: Request) -> dict[str, Any]:
    ctx: AppContext = request.app.state.ctx
    return await asyncio.to_thread(ctx.machine.disconnect)


@router.post("/machine/jog", responses={200: {"model": JogResponse}})
async def jog_machine(body: JogRequest, request: Request) -> dict[str, Any]:
    ctx: AppContext = request.app.state.ctx
    try:
        return await asyncio.to_thread(ctx.machine.jog, body.dx, body.dy, body.feed, body.dz)
    except ValueError as exc:
        raise ApiError(422, "SOFT_LIMIT", str(exc)) from exc
    except RuntimeError as exc:
        raise ApiError(422, "GRBL_REJECTED", str(exc)) from exc


@router.post("/machine/jog/cancel", responses={200: {"model": JogResponse}})
async def jog_cancel_machine(request: Request) -> dict[str, Any]:
    ctx: AppContext = request.app.state.ctx
    return await ctx.cancel_jog()


@router.post("/machine/zero", responses={200: {"model": ZeroResponse}})
async def zero_machine(body: ZeroRequest, request: Request) -> dict[str, Any]:
    ctx: AppContext = request.app.state.ctx
    return await asyncio.to_thread(ctx.machine.zero, body.axes)


@router.post("/machine/pen", responses={200: {"model": PenResponse}})
async def set_machine_pen(body: PenRequest, request: Request) -> dict[str, Any]:
    ctx: AppContext = request.app.state.ctx
    try:
        return await asyncio.to_thread(
            ctx.machine.set_pen,
            body.state,
            override_cmd=body.override_cmd,
            override_z_mm=body.override_z_mm,
            override_z_feed=body.override_z_feed,
        )
    except ValueError as exc:
        raise ApiError(422, "INVALID_PEN_CMD", str(exc)) from exc


@router.post("/machine/goto-zero", responses={200: {"model": MoveToResponse}})
async def goto_zero_machine(request: Request) -> dict[str, Any]:
    ctx: AppContext = request.app.state.ctx
    return await asyncio.to_thread(ctx.machine.goto_zero)


@router.post("/machine/move-to", responses={200: {"model": MoveToResponse}})
async def move_to_machine(body: MoveToRequest, request: Request) -> dict[str, Any]:
    ctx: AppContext = request.app.state.ctx
    try:
        return await asyncio.to_thread(
            ctx.machine.move_to,
            body.x,
            body.y,
            feed=body.feed,
            pen_up=body.pen_up,
            space=body.space,
        )
    except ValueError as exc:
        raise ApiError(422, "SOFT_LIMIT", str(exc)) from exc


@router.post("/machine/move-to-start", responses={200: {"model": MoveToStartResponse}})
async def move_to_start_machine(
    body: MoveToStartRequest,
    request: Request,
) -> dict[str, Any]:
    ctx: AppContext = request.app.state.ctx
    page = ctx.load_composed_page(body.layout_id, body.page_index)
    if page is None:
        raise ApiError(
            404,
            "PAGE_NOT_FOUND",
            f"排版 '{body.layout_id}' 第 {body.page_index + 1} 页不存在",
        )
    target = None
    profile, alignment = ctx.machine.page_mapping()
    _, shifts = await asyncio.to_thread(
        ctx.nib_compensation,
        ctx.db.get_layout(body.layout_id),
        body.page_index,
        body.stroke_index or 0,
        profile,
        machine=ctx.machine,
    )
    if body.stroke_index is not None:
        job_id = ctx.db.get_latest_job_id()
        row = ctx.db.get_job(job_id) if job_id else None
        if row is not None and row["layout_id"] == body.layout_id:
            require_same_placement(row, alignment)
        compiled = await asyncio.to_thread(
            ctx.compile_layout_page,
            body.layout_id,
            body.page_index,
            profile,
            validate_bounds=False,
            alignment=alignment,
            pen_shifts=shifts,
        )
        xy = compiled.stroke_start_xy.get(body.stroke_index)
        if xy is None:
            raise ApiError(422, "INVALID_STROKE_INDEX", f"第 {body.stroke_index + 1} 笔超出本页范围")
        target = (body.stroke_index, xy)
    try:
        first_pen = page.strokes[0].pen if page.strokes else 0
        return await asyncio.to_thread(
            ctx.machine.move_to_start, page, target, shift=shifts.get(first_pen, (0.0, 0.0))
        )
    except ValueError as exc:
        raise ApiError(422, "INVALID_TARGET", str(exc)) from exc


@router.post("/machine/home", responses={200: {"model": HomeResponse}})
async def home_machine(request: Request) -> dict[str, Any]:
    ctx: AppContext = request.app.state.ctx
    try:
        return await asyncio.to_thread(ctx.machine.home)
    except MachineStateError:
        raise
    except (ValueError, RuntimeError) as exc:
        raise ApiError(422, "HOME_FAILED", str(exc)) from exc


@router.post("/machine/raw", responses={200: {"model": RawCommandResponse}})
async def raw_command_machine(body: RawCommandRequest, request: Request) -> dict[str, Any]:
    ctx: AppContext = request.app.state.ctx
    try:
        return await asyncio.to_thread(ctx.machine.send_raw_command, body.command)
    except ValueError as exc:
        raise ApiError(422, "INVALID_COMMAND", str(exc)) from exc


@router.post("/machine/frame", responses={200: {"model": FrameCheckResponse}})
async def frame_check_machine(
    body: FrameCheckRequest,
    request: Request,
) -> dict[str, Any]:
    ctx: AppContext = request.app.state.ctx
    page = ctx.load_composed_page(body.layout_id, body.page_index)
    if page is None:
        raise ApiError(
            404,
            "PAGE_NOT_FOUND",
            f"排版 '{body.layout_id}' 第 {body.page_index + 1} 页不存在",
        )
    return await asyncio.to_thread(
        ctx.machine.frame_check,
        page.bbox,
        page_width_mm=page.width_mm,
        page_height_mm=page.height_mm,
    )


@router.post("/machine/unlock", responses={200: {"model": MachineStateResponse}})
async def unlock_machine(request: Request) -> dict[str, Any]:
    ctx: AppContext = request.app.state.ctx
    return await asyncio.to_thread(ctx.machine.unlock)


@router.post("/machine/estop", responses={200: {"model": MachineStateResponse}})
async def estop_machine(request: Request) -> dict[str, Any]:
    ctx: AppContext = request.app.state.ctx
    return await ctx.estop()


@router.get("/machine/grbl-settings", responses={200: {"model": GrblSettingsResponse}})
async def get_grbl_settings(request: Request) -> dict[str, Any]:
    """Firmware `$$` values read at connect time, with names and profile checks."""
    ctx: AppContext = request.app.state.ctx
    settings = ctx.machine.grbl_settings
    profile = ctx.machine.profile
    return {
        "settings": [
            {"key": f"${k}", "value": v, "name": GRBL_SETTING_NAMES.get(k, "")}
            for k, v in sorted(settings.items())
        ],
        "report_inches": ctx.machine.report_inches,
        "grbl_version": ctx.machine.grbl_version,
        "warnings": check_settings(profile, settings),
    }


@router.put("/machine/grbl-settings", responses={200: {"model": GrblSettingsWriteResponse}})
async def write_grbl_settings(body: GrblSettingsWriteRequest, request: Request) -> dict[str, Any]:
    """Write firmware parameters (`$N=value`, stored in GRBL EEPROM) and re-read `$$`."""
    ctx: AppContext = request.app.state.ctx
    try:
        return await asyncio.to_thread(ctx.machine.write_grbl_settings, body.settings)
    except MachineStateError:
        raise  # -> 409 INVALID_MACHINE_STATE
    except ValueError as exc:
        raise ApiError(422, "INVALID_GRBL_SETTING", str(exc)) from exc
    except RuntimeError as exc:
        raise ApiError(422, "GRBL_REJECTED", str(exc)) from exc


@router.post("/machine/macros/{index}/run", responses={200: {"model": MacroRunResponse}})
async def run_machine_macro(index: int, request: Request) -> dict[str, Any]:
    """Run user macro #index (0-based) of the active profile."""
    ctx: AppContext = request.app.state.ctx
    try:
        return await asyncio.to_thread(ctx.machine.run_macro, index)
    except MachineStateError:
        raise  # -> 409 INVALID_MACHINE_STATE
    except ValueError as exc:
        raise ApiError(422, "INVALID_MACRO", str(exc)) from exc
    except RuntimeError as exc:
        raise ApiError(422, "GRBL_REJECTED", str(exc)) from exc
