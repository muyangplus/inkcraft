"""Size calibration, pen trial, nib offset and brush (thick and thin strokes) routes."""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, Query, Request

from inkcraft.api.responses import (
    CalibrationResponse,
    MachineProfileResponse,
    MachineStateResponse,
    StepCorrectionResponse,
    StepsWrittenResponse,
)
from inkcraft.api.schemas import (
    ApplyBrushTrialRequest,
    ApplyPenTrialRequest,
    DrawBrushTrialRequest,
    DrawNibCrossRequest,
    DrawNibScalesRequest,
    DrawPenTrialRequest,
    DrawSizeLinesRequest,
    MachineProfile,
    PenOffset,
    SaveNibOffsetsRequest,
    SizeMeasurementRequest,
)
from inkcraft.api.state import ApiError, AppContext
from inkcraft.gcode.brush import brush_limits
from inkcraft.gcode.calibration import MIN_LINE_MM, default_line_mm, line_limits
from inkcraft.grbl.controller_types import MachineStateError
from inkcraft.machine.calibration import (
    AxisCorrection,
    PenTrialPlan,
    correct_steps,
    plan_pen_trial,
    step_key,
)

router = APIRouter(prefix="/machine/calibration")


def _grid(plan: PenTrialPlan) -> dict[str, Any]:
    return {
        "setting": plan.setting,
        "levels": [level.value for level in plan.levels],
        "feeds": plan.feeds,
        "current_level": plan.current_level,
        "current_feed": plan.current_feed,
        "level_step": plan.level_step,
        "level_step_max": plan.level_step_max,
        "note": plan.note,
    }


@router.get("", responses={200: {"model": CalibrationResponse}})
async def get_calibration(
    request: Request,
    paper_width_mm: float = Query(default=210.0, ge=50.0, le=2000.0),
    paper_height_mm: float = Query(default=297.0, ge=50.0, le=2000.0),
    level_step: float | None = Query(default=None, gt=0.0),
) -> dict[str, Any]:
    """What can be drawn on this machine and paper, and what has been drawn."""
    ctx: AppContext = request.app.state.ctx
    machine = ctx.machine
    profile, settings = machine.profile, machine.grbl_settings
    limits = line_limits(profile, paper_width_mm, paper_height_mm)

    def axis(direction: Any, limit: float) -> dict[str, Any]:
        key = step_key(profile, direction)
        return {
            "key": f"${key}",
            "steps": settings.get(key),
            "default_mm": default_line_mm(limit),
            "max_mm": limit,
        }

    plan, plan_error = None, None
    try:
        plan = _grid(plan_pen_trial(profile, settings, level_step))
    except ValueError as exc:
        plan_error = str(exc)
    lines, trial = machine.size_drawing, machine.pen_drawing
    nibs, brushes = machine.nib_drawing, machine.brush_drawing
    limits_z = brush_limits(profile) if profile.pen.mode == "z" else None
    return {
        "horizontal": axis("horizontal", limits[0]),
        "vertical": axis("vertical", limits[1]),
        "drawn_lines": (
            {"horizontal_mm": lines.horizontal_mm, "vertical_mm": lines.vertical_mm} if lines else None
        ),
        "previous_steps": profile.previous_steps,
        "pen_plan": plan,
        "pen_plan_error": plan_error,
        "drawn_pen_trial": _grid(trial.plan) if trial else None,
        "drawn_nib_scales": (
            {
                "pen_ids": list(nibs.pen_ids),
                "crossed": sorted(nibs.crossed),
                "checked": sorted(nibs.checked),
            }
            if nibs
            else None
        ),
        "brush_range": (
            {"lift_max_mm": limits_z.lift_mm, "press_max_mm": limits_z.press_mm} if limits_z else None
        ),
        "drawn_brush_trial": [b.model_dump() for b in brushes.levels] if brushes else None,
    }


@router.post("/size/draw", responses={200: {"model": MachineStateResponse}})
async def draw_size_lines(body: DrawSizeLinesRequest, request: Request) -> dict[str, Any]:
    """Draw one line along each machine axis. The pen must be zeroed on the paper corner."""
    ctx: AppContext = request.app.state.ctx
    limits = line_limits(ctx.machine.profile, body.paper_width_mm, body.paper_height_mm)
    lengths: list[float] = []
    for label, wanted, limit in zip(("水平", "竖直"), (body.horizontal_mm, body.vertical_mm), limits):
        length = default_line_mm(limit) if wanted is None else wanted
        if not MIN_LINE_MM <= length <= limit:
            raise ApiError(
                422, "INVALID_LENGTH", f"{label}线段长度需在 {MIN_LINE_MM:g}–{limit:g} mm 之间（当前 {length:g}）"
            )
        lengths.append(length)
    return await _draw(ctx.machine.draw_size_lines, *lengths)


def _corrections(ctx: AppContext, body: SizeMeasurementRequest) -> list[AxisCorrection]:
    lines = ctx.machine.size_drawing
    if lines is None:
        raise ApiError(409, "NO_SIZE_LINES", "没有可用的标准线段：请先画线，并在画完后测量")
    measured = [
        ("horizontal", lines.horizontal_mm, body.horizontal_mm),
        ("vertical", lines.vertical_mm, body.vertical_mm),
    ]
    try:
        out = [
            correct_steps(ctx.machine.profile, d, commanded, value, ctx.machine.grbl_settings)  # type: ignore[arg-type]
            for d, commanded, value in measured
            if value is not None
        ]
    except ValueError as exc:
        raise ApiError(422, "INVALID_MEASUREMENT", str(exc)) from exc
    if not out:
        raise ApiError(422, "INVALID_MEASUREMENT", "请至少填写一条线段的实测长度")
    return out


@router.post("/size/preview", responses={200: {"model": StepCorrectionResponse}})
async def preview_steps(body: SizeMeasurementRequest, request: Request) -> dict[str, Any]:
    """Old and new steps for the measured lengths. Writes nothing."""
    return {
        "corrections": [
            {
                "direction": c.direction,
                "key": f"${c.key}",
                "commanded_mm": c.commanded_mm,
                "measured_mm": c.measured_mm,
                "error_mm": round(c.measured_mm - c.commanded_mm, 3),
                "error_pct": round((c.measured_mm / c.commanded_mm - 1.0) * 100.0, 3),
                "old_steps": c.old_steps,
                "new_steps": c.new_steps,
                "needed": c.needed,
            }
            for c in _corrections(request.app.state.ctx, body)
        ]
    }


@router.post("/size/apply", responses={200: {"model": StepsWrittenResponse}})
async def apply_steps(body: SizeMeasurementRequest, request: Request) -> dict[str, Any]:
    """Write the corrected steps to the firmware. The work zero has to be set again afterwards."""
    ctx: AppContext = request.app.state.ctx
    needed = [c for c in _corrections(ctx, body) if c.needed]
    if not needed:
        raise ApiError(422, "NO_CHANGE_NEEDED", "实测误差在尺子读数误差以内，无需调整")
    return await _write_steps(
        ctx, {c.key: c.new_steps for c in needed}, {f"${c.key}": c.old_steps for c in needed}
    )


@router.post("/size/restore", responses={200: {"model": StepsWrittenResponse}})
async def restore_steps(request: Request) -> dict[str, Any]:
    """Undo the last size calibration."""
    ctx: AppContext = request.app.state.ctx
    previous = ctx.machine.profile.previous_steps
    if not previous:
        raise ApiError(409, "NO_PREVIOUS_STEPS", "没有可恢复的步数")
    return await _write_steps(ctx, {int(k.lstrip("$")): v for k, v in previous.items()}, {})


async def _write_steps(
    ctx: AppContext, steps: dict[int, float], previous: dict[str, float]
) -> dict[str, Any]:
    stored = _stored_profile(ctx)

    def with_expected(values: dict[int, float]) -> dict[str, float]:
        """`grbl_expected` identifies the machine by these very settings, so it has to follow."""
        return {
            k: values.get(int(k.lstrip("$")), v) if k.lstrip("$").isdigit() else v
            for k, v in stored.grbl_expected.items()
        }

    target = stored.model_copy(update={"grbl_expected": with_expected(steps)})
    # Saved before writing: even if the program dies half-way, the old values are known.
    if previous:
        _save_profile(ctx, stored.model_copy(update={"previous_steps": previous}))
    try:
        written = await asyncio.to_thread(ctx.machine.write_steps, steps, target)
    except MachineStateError:
        raise  # -> 409 INVALID_MACHINE_STATE
    except (ValueError, RuntimeError, TimeoutError) as exc:
        # Follow whatever the firmware holds now, or the next connection reports the wrong machine.
        now = {k: v for k, v in ctx.machine.grbl_settings.items() if k in steps}
        _save_profile(
            ctx,
            stored.model_copy(
                update={
                    "grbl_expected": with_expected(now),
                    "previous_steps": previous or stored.previous_steps,
                }
            ),
        )
        raise ApiError(422, "GRBL_REJECTED", f"写入步数失败：{exc}") from exc
    profile = _save_profile(ctx, target.model_copy(update={"previous_steps": previous}))
    return {
        "steps": {f"${k}": v for k, v in sorted(written.items())},
        "profile": profile.model_dump(),
    }


def _stored_profile(ctx: AppContext) -> MachineProfile:
    active = ctx.machine.base_profile
    return ctx.db.get_profile(active.profile_id) or active


def _save_profile(ctx: AppContext, profile: MachineProfile) -> MachineProfile:
    saved = ctx.db.upsert_profile(profile)
    ctx.machine.update_active_profile(saved)
    return saved


@router.post("/pen/draw", responses={200: {"model": MachineStateResponse}})
async def draw_pen_trial(body: DrawPenTrialRequest, request: Request) -> dict[str, Any]:
    """Draw the grid of pen pressures and speeds. The pen must be zeroed on the paper corner."""
    ctx: AppContext = request.app.state.ctx
    return await _draw(ctx.machine.draw_pen_trial, body.level_step)


@router.post("/pen/apply", responses={200: {"model": MachineProfileResponse}})
async def apply_pen_trial(body: ApplyPenTrialRequest, request: Request) -> dict[str, Any]:
    """Save the pen pressure and speed of the chosen cell in the active profile."""
    ctx: AppContext = request.app.state.ctx
    drawing = ctx.machine.pen_drawing
    if drawing is None:
        raise ApiError(409, "NO_PEN_TRIAL", "没有可用的试写网格：请先画网格，画完后再选")
    if ctx.machine.is_busy_with_job():
        raise ApiError(409, "JOB_ACTIVE", "书写进行中，不能修改落笔参数")
    plan = drawing.plan
    if body.level_index >= len(plan.levels) or body.feed_index >= len(plan.feeds):
        raise ApiError(422, "INVALID_CELL", "所选格子不在试写网格内")
    stored = _stored_profile(ctx)
    chosen = plan.levels[body.level_index].pen
    if stored.pen.mode != chosen.mode:
        raise ApiError(409, "PEN_MODE_CHANGED", "画完网格后笔控类型已改变，请重新画网格")
    pen = stored.pen.model_copy(update={plan.setting: getattr(chosen, plan.setting)})
    profile = stored.model_copy(update={"pen": pen, "feed_draw": plan.feeds[body.feed_index]})
    return {"profile": _save_profile(ctx, profile).model_dump()}


@router.post("/nib/scales", responses={200: {"model": MachineStateResponse}})
async def draw_nib_scales(body: DrawNibScalesRequest, request: Request) -> dict[str, Any]:
    """The first pen draws a millimetre scale for each of the others."""
    ctx: AppContext = request.app.state.ctx
    return await _draw(ctx.machine.draw_nib_scales, body.pen_ids)


@router.post("/nib/cross", responses={200: {"model": MachineStateResponse}})
async def draw_nib_cross(body: DrawNibCrossRequest, request: Request) -> dict[str, Any]:
    """The pen that has just been put in draws a cross onto its scale."""
    ctx: AppContext = request.app.state.ctx
    return await _draw(lambda: ctx.machine.draw_nib_cross(body.pen_id, check=body.check))


@router.put("/nib/offsets", responses={200: {"model": MachineProfileResponse}})
async def save_nib_offsets(body: SaveNibOffsetsRequest, request: Request) -> dict[str, Any]:
    """Store the readings. Pens not mentioned keep theirs, converted to the new reference pen."""
    ctx: AppContext = request.app.state.ctx
    if ctx.machine.is_busy_with_job():
        raise ApiError(409, "JOB_ACTIVE", "书写进行中，不能修改笔尖偏移")
    stored = _stored_profile(ctx)
    # Without a reading of its own the new reference cannot be related to the old values.
    base = stored.pen_offsets_mm.get(body.reference_pen_id)
    offsets: dict[str, PenOffset] = {}
    for pen_id, old in stored.pen_offsets_mm.items() if base is not None else ():
        x, y = round(old.x - base.x, 3), round(old.y - base.y, 3)
        if max(abs(x), abs(y)) <= 10.0:
            offsets[pen_id] = PenOffset(x=x, y=y)
    offsets |= body.offsets
    offsets[body.reference_pen_id] = PenOffset()
    profile = stored.model_copy(update={"pen_offsets_mm": offsets})
    return {"profile": _save_profile(ctx, profile).model_dump()}


@router.post("/brush/draw", responses={200: {"model": MachineStateResponse}})
async def draw_brush_trial(body: DrawBrushTrialRequest, request: Request) -> dict[str, Any]:
    """Draw basic strokes with weaker, the given, and stronger settings."""
    ctx: AppContext = request.app.state.ctx
    return await _draw(ctx.machine.draw_brush_trial, body.brush)


@router.post("/brush/apply", responses={200: {"model": MachineProfileResponse}})
async def apply_brush_trial(body: ApplyBrushTrialRequest, request: Request) -> dict[str, Any]:
    """Save the settings of the chosen row and write with them from now on."""
    ctx: AppContext = request.app.state.ctx
    drawing = ctx.machine.brush_drawing
    if drawing is None:
        raise ApiError(409, "NO_BRUSH_TRIAL", "没有可用的笔锋试写：请先试写，写完后再选")
    if ctx.machine.is_busy_with_job():
        raise ApiError(409, "JOB_ACTIVE", "书写进行中，不能修改笔锋")
    if body.level_index >= len(drawing.levels):
        raise ApiError(422, "INVALID_CELL", "所选的行不在试写范围内")
    stored = _stored_profile(ctx)
    if stored.pen.mode != "z":
        raise ApiError(409, "PEN_MODE_CHANGED", "试写后笔控类型已改变，只有步进 Z 能写出笔锋")
    pen = stored.pen.model_copy(update={"brush": drawing.levels[body.level_index]})
    return {"profile": _save_profile(ctx, stored.model_copy(update={"pen": pen})).model_dump()}


async def _draw(fn: Any, *args: Any) -> dict[str, Any]:
    try:
        return await asyncio.to_thread(fn, *args)
    except ValueError as exc:
        raise ApiError(422, "CANNOT_DRAW", str(exc)) from exc
