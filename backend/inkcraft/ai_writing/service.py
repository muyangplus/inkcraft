"""Send one request to the chosen provider and pass the answer on piece by piece."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import aclosing
import json
import logging
from pathlib import Path
import time
from typing import Any

import httpx2

from inkcraft.ai_writing.errors import AiWritingError, safe_detail
from inkcraft.ai_writing.prompts import Prompt
from inkcraft.ai_writing.providers import PROVIDERS, Delta, End, EndReason, Failure, Thinking, read_sse
from inkcraft.ai_writing.settings import AiSettingsStore, Connection, is_loopback

logger = logging.getLogger(__name__)

CONNECT_TIMEOUT_S = 15.0
# Longest silence. Local models are loaded first, and some services queue requests.
IDLE_TIMEOUT_S = 180.0
TOTAL_TIMEOUT_S = 900.0
MAX_OUTPUT_CHARS = 200_000
MAX_ERROR_BYTES = 64 * 1024
# A second one leaves room for a restart while the first is still being closed
MAX_ACTIVE = 2

_BALANCE_CODES = frozenset(
    {
        "insufficient_quota",
        "billing_error",
        "enforced_spend_limit_reached",
        "insufficient_balance",
        "arrearage",
    }
)
_BALANCE_WORDS = ("insufficient balance", "insufficient_quota", "credit balance", "余额", "欠费")
_TOO_LONG_WORDS = ("context_length_exceeded", "maximum context length", "prompt is too long")
_NO_MODEL_WORDS = ("model_not_found", "model not exist", "model does not exist", "model_not_exist")


def _fields_of(error: Any) -> tuple[str, str, set[str]]:
    """Message, everything searchable in lower case, and the codes of a provider's error."""
    if not isinstance(error, dict):
        text = error if isinstance(error, str) else ""
        return text, text.lower(), set()
    details = error.get("details")
    codes = [
        error.get("type"),
        error.get("code"),
        details.get("error_code") if isinstance(details, dict) else None,
    ]
    names = {str(c).lower() for c in codes if c}
    message = str(error.get("message") or "")
    return message, " ".join([message.lower(), *names]), names


def _explain(status: int | None, error: Any, secret: str | None) -> AiWritingError:
    """Turn a provider's refusal into something the user can act on."""
    message, haystack, codes = _fields_of(error)
    detail = safe_detail(message, secret)
    if status in (401, 403) or codes & {"authentication_error", "permission_error", "invalid_api_key"}:
        # These messages like to quote the key, so they are not passed on at all
        return AiWritingError("AI_KEY_REJECTED", "服务商拒绝了密钥：密钥无效、已过期，或没有使用该模型的权限")
    if status == 402 or codes & _BALANCE_CODES or any(w in haystack for w in _BALANCE_WORDS):
        return AiWritingError("AI_NO_BALANCE", "服务商账户余额不足或已达用量上限，请到服务商处查看", detail)
    if status == 429 or "rate_limit_error" in codes:
        return AiWritingError("AI_RATE_LIMITED", "请求过于频繁或额度已用完，请稍后再试", detail)
    if any(w in haystack for w in _NO_MODEL_WORDS):
        return AiWritingError("AI_MODEL_NOT_FOUND", "服务商没有这个模型，请检查模型名", detail)
    if status == 404 or "not_found_error" in codes:
        return AiWritingError(
            "AI_MODEL_NOT_FOUND", "模型不存在，或接口地址不对，请检查模型名和接口地址", detail
        )
    if status == 413 or any(w in haystack for w in _TOO_LONG_WORDS):
        return AiWritingError("AI_TEXT_TOO_LONG", "内容超过了该模型的长度限制，请分段处理", detail)
    if status in (408, 504) or "timeout_error" in codes:
        return AiWritingError("AI_TIMEOUT", "服务商处理超时，请稍后再试", detail)
    if (status or 0) >= 500 or codes & {"overloaded_error", "api_error", "server_error"}:
        return AiWritingError("AI_PROVIDER_DOWN", "服务商暂时不可用或过于繁忙，请稍后再试", detail)
    if status is None:
        return AiWritingError("AI_STREAM_BROKEN", "服务商中途报错，内容不完整", detail)
    return AiWritingError("AI_REQUEST_REFUSED", f"服务商没有接受这次请求（{status}）", detail)


def _error_object(body: bytes) -> Any:
    try:
        data = json.loads(body)
    except (ValueError, RecursionError):
        return None  # e.g. an HTML page of a proxy
    if isinstance(data, list) and data:
        data = data[0]
    if not isinstance(data, dict):
        return None
    return data.get("error") or data


class _ThinkFilter:
    """Drop a leading ``<think>…</think>`` part, which some local servers mix into the text."""

    OPEN, CLOSE = "<think>", "</think>"

    def __init__(self) -> None:
        self._held = ""
        self._state = "start"

    def feed(self, text: str) -> str:
        if self._state == "text":
            return text
        self._held += text
        if self._state == "start":
            head = self._held.lstrip()
            if head.startswith(self.OPEN):
                self._state = "thinking"
            elif not self.OPEN.startswith(head):
                self._state = "text"
                return head
            else:
                return ""
        _, found, rest = self._held.partition(self.CLOSE)
        if not found:
            return ""
        self._state, self._held = "start", rest
        return self.feed("")

    @property
    def thinking(self) -> bool:
        return self._state == "thinking"

    def flush(self) -> str:
        """Text held back because it might have become a tag."""
        return self._held.lstrip() if self._state == "start" else ""


class AiWritingService:
    def __init__(self, data_dir: Path) -> None:
        self.settings = AiSettingsStore(data_dir)
        self._active = 0

    def reserve(self) -> None:
        """Take a slot for ``generate``, which gives it back. Raises before anything is sent."""
        if self._active >= MAX_ACTIVE:
            raise AiWritingError("AI_BUSY", "已有内容正在生成，请先停止或等它完成")
        self._active += 1

    def release(self) -> None:
        self._active -= 1

    async def generate(self, connection: Connection, prompt: Prompt) -> AsyncGenerator[dict[str, Any]]:
        """Events for the workbench; a failure is the last event. Closing this ends the request."""
        started = time.monotonic()
        outcome = "stopped"
        try:
            async with aclosing(self._run(connection, prompt)) as events:
                async for event in events:
                    if event["type"] == "done":
                        outcome = event["reason"]
                    yield event
        except AiWritingError as exc:
            outcome = exc.code
            yield {"type": "error", "code": exc.code, "message": exc.message, "detail": exc.detail}
        except Exception as exc:
            # The text of an unexpected exception may quote the request, so only its type is kept
            outcome = type(exc).__name__
            yield {"type": "error", "code": "AI_FAILED", "message": "生成失败，请重试", "detail": None}
        finally:
            logger.info("AI writing request ended: %s after %.1f s", outcome, time.monotonic() - started)

    async def _run(self, connection: Connection, prompt: Prompt) -> AsyncGenerator[dict[str, Any]]:
        provider = PROVIDERS[connection.protocol]
        body = provider.body(connection, prompt)
        try:
            # Loading the certificates takes a while, which must not hold up an E-Stop request
            client = await asyncio.to_thread(self._client, connection)
            async with client:
                async with aclosing(self._attempt(client, connection, body)) as events:
                    async for event in events:
                        yield event
        except httpx2.ConnectTimeout as exc:
            raise AiWritingError("AI_UNREACHABLE", "连接服务商超时，请检查网络、代理和接口地址") from exc
        except httpx2.TimeoutException as exc:
            raise AiWritingError("AI_TIMEOUT", "服务商太久没有回应，已停止等待") from exc
        except httpx2.ConnectError as exc:
            hint = (
                "请确认本机的模型服务已经启动"
                if is_loopback(connection.base_url)
                else "请检查网络、代理和接口地址"
            )
            raise AiWritingError("AI_UNREACHABLE", f"连不上服务商，{hint}") from exc
        except httpx2.ProxyError as exc:
            raise AiWritingError("AI_UNREACHABLE", "系统代理拒绝了连接，请检查代理设置") from exc
        except httpx2.HTTPError as exc:
            raise AiWritingError("AI_STREAM_BROKEN", "与服务商的连接中断，内容不完整") from exc

    @staticmethod
    def _client(connection: Connection) -> httpx2.AsyncClient:
        return httpx2.AsyncClient(
            timeout=httpx2.Timeout(IDLE_TIMEOUT_S, connect=CONNECT_TIMEOUT_S),
            # A redirect would hand the key and the manuscript to an address nobody agreed to
            follow_redirects=False,
            # The system proxy is for remote addresses; plain http to it would expose the key
            trust_env=not is_loopback(connection.base_url),
        )

    async def _attempt(
        self, client: httpx2.AsyncClient, connection: Connection, body: dict[str, Any]
    ) -> AsyncGenerator[dict[str, Any]]:
        provider = PROVIDERS[connection.protocol]
        headers = {
            **provider.headers(connection),
            "Accept": "text/event-stream",
            "Accept-Encoding": "identity",
        }
        deadline = time.monotonic() + TOTAL_TIMEOUT_S
        async with client.stream("POST", connection.request_url, headers=headers, json=body) as response:
            if response.is_success:
                async with aclosing(self._read(response, connection, deadline)) as events:
                    async for event in events:
                        yield event
                return
            if 300 <= response.status_code < 400:
                raise AiWritingError(
                    "AI_REDIRECTED", "接口地址跳转到了别处，为保护密钥没有跟随，请填写服务商给出的最终地址"
                )
            error = _error_object(await self._error_body(response, deadline))
        message = _fields_of(error)[0]
        if response.status_code == 400 and "max_tokens" in body and "max_completion_tokens" in message:
            # Newer OpenAI models accept the limit only under its new name. Nothing was generated yet.
            renamed = {k: v for k, v in body.items() if k != "max_tokens"}
            renamed["max_completion_tokens"] = body["max_tokens"]
            async with aclosing(self._attempt(client, connection, renamed)) as events:
                async for event in events:
                    yield event
            return
        raise _explain(response.status_code, error, connection.api_key)

    @staticmethod
    async def _error_body(response: httpx2.Response, deadline: float) -> bytes:
        body = b""
        async for chunk in response.aiter_bytes():
            body += chunk
            if len(body) > MAX_ERROR_BYTES or time.monotonic() > deadline:
                break
        return body[:MAX_ERROR_BYTES]

    async def _read(
        self, response: httpx2.Response, connection: Connection, deadline: float
    ) -> AsyncGenerator[dict[str, Any]]:
        provider = PROVIDERS[connection.protocol]
        if "text/html" in response.headers.get("content-type", ""):
            raise AiWritingError("AI_BAD_RESPONSE", "这个地址返回的是网页而不是模型接口，请检查接口地址")

        async def chunks() -> AsyncIterator[bytes]:
            async for chunk in response.aiter_bytes():
                if time.monotonic() > deadline:
                    raise AiWritingError("AI_TIMEOUT", "生成时间过长，已停止")
                yield chunk

        think = _ThinkFilter()
        thinking = recognised = False
        length = 0
        blank = True
        reason: EndReason | None = None
        async for data in read_sse(chunks()):
            for event in provider.events(data):
                recognised = True
                text = ""
                if isinstance(event, Failure):
                    raise _explain(None, event.error, connection.api_key)
                if isinstance(event, End):
                    reason = event.reason
                    text = think.flush()
                elif isinstance(event, Delta):
                    text = think.feed(event.text)
                if (isinstance(event, Thinking) or think.thinking) and not thinking:
                    thinking = True
                    yield {"type": "thinking"}
                if text:
                    text = text[: MAX_OUTPUT_CHARS - length]
                    length += len(text)
                    blank = blank and not text.strip()
                    yield {"type": "delta", "text": text}
                if length >= MAX_OUTPUT_CHARS:
                    yield {"type": "done", "reason": "truncated"}
                    return
            if reason is not None:
                break  # whatever follows is only bookkeeping
        if reason is None:
            if not recognised:
                raise AiWritingError("AI_BAD_RESPONSE", "服务商没有返回可识别的内容，请检查接口地址和协议")
            raise AiWritingError("AI_STREAM_BROKEN", "与服务商的连接中断，内容不完整")
        if blank:
            if reason == "truncated":
                raise AiWritingError(
                    "AI_EMPTY", "还没写出正文就达到了长度上限（思考过程也计入），请在设置里调高「最长输出」"
                )
            if reason == "filtered":
                raise AiWritingError("AI_FILTERED", "服务商拒绝生成这段内容")
            raise AiWritingError("AI_EMPTY", "服务商返回了空内容，请换个说法再试")
        yield {"type": "done", "reason": reason}
