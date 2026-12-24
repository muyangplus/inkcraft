"""WebSocket /ws/telemetry endpoint implementing Contract v1 S->C & C->S protocol."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
import logging
import time
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from inkcraft.api.schemas import WsEnvelope
from inkcraft.api.state import AppContext

logger = logging.getLogger(__name__)
router = APIRouter()


@router.websocket("/ws/telemetry")
async def ws_telemetry(websocket: WebSocket) -> None:
    await websocket.accept()
    ctx: AppContext = websocket.app.state.ctx
    loop = asyncio.get_running_loop()
    sub = ctx.event_bus.subscribe(loop=loop, include_serial_log=False)

    # Send immediate snapshot on connect so UI syncs without waiting for next poll
    try:
        init_env = WsEnvelope(
            v=1,
            type="machine.status",
            seq=ctx.event_bus.seq,
            ts=int(time.time() * 1000),
            data=ctx.machine.get_status_snapshot(),
        ).model_dump()
        await websocket.send_json(init_env)
    except Exception:
        ctx.event_bus.unsubscribe(sub)
        return

    async def _sender() -> None:
        while True:
            msg = await sub.queue.get()
            await websocket.send_json(msg)

    # Jogs wait for the machine, so they run beside the receiver: a later E-Stop or cancel must not
    # queue behind them.
    jogs: asyncio.Queue[tuple[float, float, float | None]] = asyncio.Queue()

    def _drop_pending_jogs() -> None:
        while not jogs.empty():
            jogs.get_nowait()

    async def _jogger() -> None:
        while True:
            dx, dy, feed = await jogs.get()
            try:
                await asyncio.to_thread(ctx.machine.jog, dx, dy, feed)
            except Exception as exc:
                _reject_jog(exc)

    def _reject_jog(exc: Exception) -> None:
        ctx.event_bus.publish(
            "alarm",
            {"code": "JOG_REJECTED", "message": str(exc), "severity": "warn"},
        )

    async def _stop(stop: Callable[[], Awaitable[dict[str, Any]]], failed: str) -> None:
        """A stop that fails is reported, and must not take the connection for the next one with it."""
        try:
            await stop()
        except Exception as exc:
            logger.exception("Stop over the WebSocket failed")
            ctx.event_bus.publish(
                "alarm",
                {"code": "STOP_FAILED", "message": f"{failed}（{exc}）", "severity": "critical"},
            )

    async def _receiver() -> None:
        while True:
            payload = await websocket.receive_json()
            if not isinstance(payload, dict):
                continue
            msg_type = str(payload.get("type", ""))
            data: dict[str, Any] = (
                payload.get("data") if isinstance(payload.get("data"), dict) else {}
            )

            if msg_type == "ping":
                now_ms = int(time.time() * 1000)
                pong = WsEnvelope(
                    v=1,
                    type="pong",
                    seq=ctx.event_bus.seq,
                    ts=now_ms,
                    data={"ts": now_ms},
                ).model_dump()
                await websocket.send_json(pong)

            elif msg_type == "subscribe":
                serial_log = bool(data.get("serial_log", False))
                ctx.event_bus.set_serial_log(sub, serial_log)

            elif msg_type == "jog":
                try:
                    dx = float(data.get("dx", 0.0))
                    dy = float(data.get("dy", 0.0))
                    feed = float(data["feed"]) if "feed" in data and data["feed"] is not None else None
                    jogs.put_nowait((dx, dy, feed))
                except (TypeError, ValueError) as exc:
                    _reject_jog(exc)

            elif msg_type == "jog.cancel":
                _drop_pending_jogs()
                await _stop(ctx.cancel_jog, "点动没有停下，请按急停")

            elif msg_type == "estop":
                # Execute immediately off the event loop so 0x18 fires with minimal latency
                _drop_pending_jogs()
                await _stop(ctx.estop, "急停没有完成，请立即切断写字机电源")

    sender_task = asyncio.create_task(_sender())
    receiver_task = asyncio.create_task(_receiver())
    jogger_task = asyncio.create_task(_jogger())

    try:
        done, pending = await asyncio.wait(
            {sender_task, receiver_task},
            return_when=asyncio.FIRST_COMPLETED,
        )
        for task in pending:
            task.cancel()
        for task in done:
            exc = task.exception()
            if exc is not None and not isinstance(exc, (WebSocketDisconnect, asyncio.CancelledError)):
                logger.debug("WS telemetry task ended with: %s", exc)
    except WebSocketDisconnect:
        pass
    finally:
        sender_task.cancel()
        receiver_task.cancel()
        jogger_task.cancel()
        ctx.event_bus.unsubscribe(sub)
