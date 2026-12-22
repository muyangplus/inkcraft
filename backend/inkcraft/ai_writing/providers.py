"""The two request formats in common use, reduced to what writing needs: text in, text out."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
import json
from typing import Any, Literal, Protocol as TypingProtocol

from inkcraft.ai_writing.errors import AiWritingError
from inkcraft.ai_writing.prompts import Prompt
from inkcraft.ai_writing.settings import Connection

ANTHROPIC_VERSION = "2026-10-21"
# A single event is a few hundred bytes; more than this is not a model answering
MAX_EVENT_BYTES = 1024 * 1024

EndReason = Literal["complete", "truncated", "filtered"]


@dataclass(frozen=True)
class Delta:
    text: str


@dataclass(frozen=True)
class Thinking:
    """The model is reasoning; the reasoning itself is not passed on."""


@dataclass(frozen=True)
class End:
    reason: EndReason


@dataclass(frozen=True)
class Failure:
    """An error object inside a stream that had started normally."""

    error: Any


Event = Delta | Thinking | End | Failure


class Provider(TypingProtocol):
    def headers(self, connection: Connection) -> dict[str, str]: ...

    def body(self, connection: Connection, prompt: Prompt) -> dict[str, Any]: ...

    def events(self, data: dict[str, Any]) -> list[Event]: ...


class OpenAiCompatible:
    """Chat Completions, which most providers and local servers such as Ollama also offer."""

    def headers(self, connection: Connection) -> dict[str, str]:
        return {"Authorization": f"Bearer {connection.api_key}"} if connection.api_key else {}

    def body(self, connection: Connection, prompt: Prompt) -> dict[str, Any]:
        return {
            "model": connection.model,
            "messages": [
                {"role": "system", "content": prompt.system},
                {"role": "user", "content": prompt.user},
            ],
            "max_tokens": connection.max_output_tokens,
            "stream": True,
        }

    def events(self, data: dict[str, Any]) -> list[Event]:
        if data.get("error"):
            return [Failure(data["error"])]
        choices = data.get("choices")
        if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
            return []  # e.g. the usage report at the end
        choice, events = choices[0], list[Event]()
        delta = choice.get("delta")
        if isinstance(delta, dict):
            if delta.get("reasoning_content") or delta.get("reasoning"):
                events.append(Thinking())
            if isinstance(delta.get("content"), str) and delta["content"]:
                events.append(Delta(delta["content"]))
        finish = choice.get("finish_reason")
        if finish:
            reasons: dict[str, EndReason] = {
                "length": "truncated",
                "insufficient_system_resource": "truncated",  # DeepSeek
                "content_filter": "filtered",
            }
            events.append(End(reasons.get(str(finish), "complete")))
        return events


class AnthropicMessages:
    def headers(self, connection: Connection) -> dict[str, str]:
        return {"x-api-key": connection.api_key or "", "anthropic-version": ANTHROPIC_VERSION}

    def body(self, connection: Connection, prompt: Prompt) -> dict[str, Any]:
        return {
            "model": connection.model,
            "system": prompt.system,
            "messages": [{"role": "user", "content": prompt.user}],
            "max_tokens": connection.max_output_tokens,
            "stream": True,
        }

    def events(self, data: dict[str, Any]) -> list[Event]:
        kind, delta = data.get("type"), data.get("delta")
        if kind == "error":
            return [Failure(data.get("error"))]
        if not isinstance(delta, dict):
            return []
        if kind == "content_block_delta":
            if delta.get("type") == "text_delta" and isinstance(delta.get("text"), str) and delta["text"]:
                return [Delta(delta["text"])]
            return [Thinking()] if delta.get("type") == "thinking_delta" else []
        if kind == "message_delta" and delta.get("stop_reason"):
            reasons: dict[str, EndReason] = {
                "max_tokens": "truncated",
                "model_context_window_exceeded": "truncated",
                "refusal": "filtered",
            }
            return [End(reasons.get(str(delta["stop_reason"]), "complete"))]
        return []


PROVIDERS: dict[str, Provider] = {"openai": OpenAiCompatible(), "anthropic": AnthropicMessages()}


async def read_sse(chunks: AsyncIterator[bytes]) -> AsyncIterator[dict[str, Any]]:
    """JSON payloads of a server-sent event stream; comments and event names are not needed."""
    buffer = bytearray()
    data: list[bytes] = []
    size = 0
    async for chunk in chunks:
        buffer += chunk
        *lines, rest = bytes(buffer).replace(b"\r\n", b"\n").split(b"\n")
        buffer = bytearray(rest)
        for line in lines:
            if line.startswith(b"data:"):
                data.append(line[5:].strip())
                size += len(line)
            elif not line.strip() and data:
                payload, data, size = b"\n".join(data), [], 0
                if (event := _parse(payload)) is not None:
                    yield event
        if len(buffer) + size > MAX_EVENT_BYTES:
            raise AiWritingError("AI_BAD_RESPONSE", "服务商返回的数据格式不对，请检查接口地址和协议")
    if buffer.startswith(b"data:"):
        data.append(bytes(buffer[5:]).strip())
    # Some servers leave out the empty line after the last event
    if data and (event := _parse(b"\n".join(data))) is not None:
        yield event


def _parse(payload: bytes) -> dict[str, Any] | None:
    if payload == b"[DONE]":
        return None
    try:
        event = json.loads(payload)
    except (ValueError, RecursionError):
        return None
    return event if isinstance(event, dict) else None
