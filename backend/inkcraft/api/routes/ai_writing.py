"""Settings and generation for writing with a language model. Only text goes in and out."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator, Callable
from contextlib import aclosing
import json
from typing import Any

from fastapi import APIRouter, Request
from starlette.responses import Response
from starlette.types import Receive, Scope, Send

from inkcraft.ai_writing.errors import AiWritingError
from inkcraft.ai_writing.prompts import build_prompt
from inkcraft.ai_writing.service import AiWritingService
from inkcraft.api.responses import AiSettingsResponse, AiStreamEvent
from inkcraft.api.schemas import AiConsentRequest, AiGenerateRequest, AiSettingsRequest
from inkcraft.api.state import ApiError

router = APIRouter()

_LOOPBACK_CLIENTS = frozenset({"127.0.0.1", "::1", "::ffff:127.0.0.1"})
_CONFLICTS = frozenset(
    {"AI_NOT_CONFIGURED", "AI_NO_KEY", "AI_NOT_CONFIRMED", "AI_SETTINGS_CHANGED", "AI_BUSY"}
)


def _local_service(request: Request) -> AiWritingService:
    """The API has no login, so others on the network could spend the owner's money."""
    if request.client is None or request.client.host not in _LOOPBACK_CLIENTS:
        raise ApiError(403, "LOCAL_ONLY", "只能在运行墨迹工坊的电脑上使用 AI 写作")
    return request.app.state.ctx.ai


def _refusal(exc: AiWritingError) -> ApiError:
    return ApiError(409 if exc.code in _CONFLICTS else 422, exc.code, exc.message)


async def _settings_call(fn: Callable[[], dict[str, Any]]) -> dict[str, Any]:
    try:
        return await asyncio.to_thread(fn)
    except AiWritingError as exc:
        raise _refusal(exc) from None
    except OSError:
        raise ApiError(500, "AI_SETTINGS_NOT_SAVED", "无法写入数据目录，设置没有保存") from None


@router.get("/ai/settings", responses={200: {"model": AiSettingsResponse}})
async def get_ai_settings(request: Request) -> dict[str, Any]:
    return await _settings_call(_local_service(request).settings.status)


@router.put("/ai/settings", responses={200: {"model": AiSettingsResponse}})
async def put_ai_settings(body: AiSettingsRequest, request: Request) -> dict[str, Any]:
    """Changing the protocol or the address deletes the stored key and asks for consent again."""
    store = _local_service(request).settings
    return await _settings_call(
        lambda: store.save(
            protocol=body.protocol,
            base_url=body.base_url,
            model=body.model,
            max_output_tokens=body.max_output_tokens,
            api_key=body.api_key.get_secret_value() if body.api_key else None,
        )
    )


@router.delete("/ai/key", responses={200: {"model": AiSettingsResponse}})
async def delete_ai_key(request: Request) -> dict[str, Any]:
    return await _settings_call(_local_service(request).settings.clear_key)


@router.put("/ai/consent", responses={200: {"model": AiSettingsResponse}})
async def put_ai_consent(body: AiConsentRequest, request: Request) -> dict[str, Any]:
    """Record or withdraw the user's agreement to send text to the provider."""
    store = _local_service(request).settings
    return await _settings_call(lambda: store.set_consent(body.accepted, body.request_url))


class _EventStream(Response):
    """JSON lines that stop being produced as soon as the browser goes away.

    Starlette's own streaming response only notices this while it is sending, depending on the
    server, and a model can stay silent for minutes while it costs money.
    """

    media_type = "application/x-ndjson"

    def __init__(
        self,
        events: AsyncGenerator[dict[str, Any]],
        on_close: Callable[[], None],
    ) -> None:
        super().__init__(headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})
        del self.headers["content-length"]
        self._events = events
        self._on_close = on_close

    async def _send_events(self, send: Send) -> None:
        await send({"type": "http.response.start", "status": self.status_code, "headers": self.raw_headers})
        async with aclosing(self._events) as events:
            async for event in events:
                line = json.dumps(event, ensure_ascii=False) + "\n"
                await send({"type": "http.response.body", "body": line.encode(), "more_body": True})
        await send({"type": "http.response.body", "body": b"", "more_body": False})

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        async def disconnected() -> None:
            while (await receive())["type"] != "http.disconnect":
                pass

        sender = asyncio.create_task(self._send_events(send))
        watcher = asyncio.create_task(disconnected())
        try:
            await asyncio.wait({sender, watcher}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            sender.cancel()
            watcher.cancel()
            await asyncio.gather(sender, watcher, return_exceptions=True)
            self._on_close()


@router.post(
    "/ai/generate",
    # FastAPI cannot describe JSON lines; the schema is that of a single line
    responses={
        200: {"model": AiStreamEvent, "description": "JSON lines (application/x-ndjson), one object per line"}
    },
)
async def generate_text(body: AiGenerateRequest, request: Request) -> Response:
    """Write or revise text. Nothing is stored; closing the connection cancels the request upstream."""
    service = _local_service(request)
    try:
        prompt = build_prompt(body.action, body.text, body.instruction)
        connection = await asyncio.to_thread(service.settings.connection, body.request_url, body.model)
        service.reserve()
    except AiWritingError as exc:
        raise _refusal(exc) from None
    return _EventStream(service.generate(connection, prompt), service.release)
