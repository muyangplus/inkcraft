"""Where the text goes and with which key. Everything stays in the data folder of this computer."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
import ipaddress
import json
import logging
import os
from pathlib import Path
import threading
from typing import Any, Literal
from urllib.parse import urlsplit

from inkcraft.ai_writing.errors import AiWritingError

logger = logging.getLogger(__name__)

Protocol = Literal["openai", "anthropic"]

DEFAULT_MAX_OUTPUT_TOKENS = 8192
_REQUEST_PATHS: dict[str, str] = {"openai": "/chat/completions", "anthropic": "/v1/messages"}

# Addresses as given in the documentation of each provider. Model names are left to the user,
# because they change too often to be listed here.
PRESETS: tuple[dict[str, str], ...] = (
    {"id": "openai", "label": "OpenAI", "protocol": "openai", "base_url": "https://api.openai.com/v1"},
    {
        "id": "anthropic",
        "label": "Anthropic",
        "protocol": "anthropic",
        "base_url": "https://api.anthropic.com",
    },
    {"id": "deepseek", "label": "DeepSeek", "protocol": "openai", "base_url": "https://api.deepseek.com"},
    {
        "id": "dashscope",
        "label": "阿里云百炼（北京）",
        "protocol": "openai",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
    },
    {
        "id": "moonshot",
        "label": "Kimi（月之暗面）",
        "protocol": "openai",
        "base_url": "https://api.moonshot.cn/v1",
    },
    {
        "id": "zhipu",
        "label": "智谱 GLM",
        "protocol": "openai",
        "base_url": "https://open.bigmodel.cn/api/paas/v4",
    },
    {
        "id": "siliconflow",
        "label": "硅基流动",
        "protocol": "openai",
        "base_url": "https://api.siliconflow.cn/v1",
    },
    {"id": "ollama", "label": "本机 Ollama", "protocol": "openai", "base_url": "http://localhost:11434/v1"},
)


def is_loopback(base_url: str) -> bool:
    host = urlsplit(base_url).hostname or ""
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def normalize_base_url(raw: str, protocol: Protocol) -> str:
    """Check an address and bring it into the form it is stored and compared in."""
    value = raw.strip()
    try:
        url = urlsplit(value)
        port_ok = url.port != 0
    except ValueError:
        port_ok = False
    if not port_ok or not url.hostname or url.scheme not in ("http", "https"):
        raise AiWritingError("AI_BAD_ADDRESS", "接口地址应以 https:// 开头，例如 https://api.example.com/v1")
    if not value.isascii() or "\\" in value or any(c.isspace() or not c.isprintable() for c in value):
        raise AiWritingError("AI_BAD_ADDRESS", "接口地址含有空格或特殊字符，请检查")
    if url.username is not None or url.password is not None:
        raise AiWritingError("AI_BAD_ADDRESS", "接口地址里不能带用户名或密码，密钥请填在密钥栏")
    if "?" in value or "#" in value:
        raise AiWritingError("AI_BAD_ADDRESS", "接口地址里不能带 ? 或 # 之后的内容，密钥请填在密钥栏")
    if url.scheme == "http" and not is_loopback(value):
        raise AiWritingError(
            "AI_BAD_ADDRESS", "http 地址会明文传送密钥和文稿，只允许用于本机；其他地址请用 https"
        )
    path = url.path.rstrip("/")
    # Documentation often shows the address of the request itself
    for suffix in ("/v1/messages", "/v1") if protocol == "anthropic" else ("/chat/completions",):
        if path.endswith(suffix):
            path = path[: -len(suffix)].rstrip("/")
            break
    return f"{url.scheme}://{url.netloc.lower()}{path}"


def clean_key(raw: str) -> str:
    key = raw.strip()
    if not key.isascii() or not key.isprintable() or " " in key:
        # The value itself must not be part of the message
        raise AiWritingError("AI_BAD_KEY", "密钥含有空格、中文或特殊字符，请重新复制")
    return key


@dataclass(frozen=True)
class Connection:
    """All a request needs, read in one go so that a key never meets another address."""

    protocol: Protocol
    base_url: str
    model: str
    max_output_tokens: int
    api_key: str | None = field(repr=False)

    @property
    def request_url(self) -> str:
        return self.base_url + _REQUEST_PATHS[self.protocol]


@dataclass(frozen=True)
class _Stored:
    protocol: Protocol | None = None
    base_url: str = ""
    model: str = ""
    max_output_tokens: int = DEFAULT_MAX_OUTPUT_TOKENS
    confirmed: bool = False

    @property
    def endpoint(self) -> str:
        return f"{self.protocol} {self.base_url}"


def _read_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_private(path: Path, data: dict[str, Any]) -> None:
    """Replace a file that only its owner may read; it is never readable by others in between."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.unlink(missing_ok=True)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


class AiSettingsStore:
    """The key lives in a file of its own, together with the one address it may be sent to."""

    def __init__(self, data_dir: Path) -> None:
        self._settings_path = data_dir / "ai_settings.json"
        self._key_path = data_dir / "ai_key.json"
        self._lock = threading.Lock()

    # ------------------------------------------------------------------
    # Files
    # ------------------------------------------------------------------

    def _load(self) -> _Stored:
        raw = _read_json(self._settings_path)
        if not raw:
            return _Stored()
        try:
            protocol = raw["protocol"]
            if protocol not in _REQUEST_PATHS:
                raise ValueError("protocol")
            stored = _Stored(
                protocol=protocol,
                base_url=normalize_base_url(str(raw["base_url"]), protocol),
                model=str(raw["model"]),
                max_output_tokens=int(raw.get("max_output_tokens", DEFAULT_MAX_OUTPUT_TOKENS)),
            )
        except (KeyError, TypeError, ValueError, AiWritingError):
            logger.warning("Ignoring invalid AI writing settings")
            return _Stored()
        # Compared with the address, so consent never carries over to a file edited by hand
        return replace(stored, confirmed=raw.get("confirmed_for") == stored.endpoint)

    def _save(self, stored: _Stored) -> None:
        _write_private(
            self._settings_path,
            {
                "protocol": stored.protocol,
                "base_url": stored.base_url,
                "model": stored.model,
                "max_output_tokens": stored.max_output_tokens,
                "confirmed_for": stored.endpoint if stored.confirmed else None,
            },
        )

    def _load_key(self, stored: _Stored) -> str | None:
        raw = _read_json(self._key_path)
        key = raw.get("api_key")
        return key if isinstance(key, str) and key and raw.get("for") == stored.endpoint else None

    def _key_is_private(self) -> bool | None:
        """Whether other accounts are kept out; None without a key. Windows has no such mode bits."""
        try:
            return os.name != "nt" and self._key_path.stat().st_mode & 0o077 == 0
        except OSError:
            return None

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def _status(self) -> dict[str, Any]:
        stored = self._load()
        configured = stored.protocol is not None
        has_key = self._load_key(stored) is not None
        needs_key = not (configured and stored.protocol == "openai" and is_loopback(stored.base_url))
        return {
            "protocol": stored.protocol,
            "base_url": stored.base_url,
            "model": stored.model,
            "max_output_tokens": stored.max_output_tokens,
            "request_url": stored.base_url + _REQUEST_PATHS[stored.protocol] if stored.protocol else None,
            "is_local": configured and is_loopback(stored.base_url),
            "has_key": has_key,
            "key_required": needs_key,
            "key_is_private": self._key_is_private() if has_key else None,
            "confirmed": stored.confirmed,
            "ready": configured and stored.confirmed and (has_key or not needs_key),
            "presets": list(PRESETS),
        }

    def status(self) -> dict[str, Any]:
        """What the workbench may know. Never contains the key or a part of it."""
        with self._lock:
            return self._status()

    def save(
        self, *, protocol: Protocol, base_url: str, model: str, max_output_tokens: int, api_key: str | None
    ) -> dict[str, Any]:
        """Save the provider. A new address drops the old key and the consent given for the old one."""
        address = normalize_base_url(base_url, protocol)
        key = clean_key(api_key) if api_key else None
        name = model.strip()
        if not name or not name.isprintable():
            raise AiWritingError("AI_BAD_MODEL", "请填写模型名")
        with self._lock:
            old = self._load()
            new = _Stored(
                protocol=protocol, base_url=address, model=name, max_output_tokens=max_output_tokens
            )
            if new.endpoint == old.endpoint:
                new = replace(new, confirmed=old.confirmed)
            else:
                self._key_path.unlink(missing_ok=True)
            self._save(new)
            if key:
                _write_private(self._key_path, {"for": new.endpoint, "api_key": key})
            return self._status()

    def clear_key(self) -> dict[str, Any]:
        with self._lock:
            self._key_path.unlink(missing_ok=True)
            return self._status()

    def set_consent(self, accepted: bool, request_url: str) -> dict[str, Any]:
        """``request_url`` is the address the user was shown; it may have changed in another tab."""
        with self._lock:
            stored = self._load()
            if stored.protocol is None:
                raise AiWritingError("AI_NOT_CONFIGURED", "请先选择服务商并保存设置")
            if accepted and self._status()["request_url"] != request_url:
                raise AiWritingError("AI_SETTINGS_CHANGED", "服务商设置已在别处更改，请核对后重新确认")
            self._save(replace(stored, confirmed=accepted))
            return self._status()

    def connection(self, expected_url: str, expected_model: str) -> Connection:
        """What to send with, provided that it is still what the user sees on the screen."""
        with self._lock:
            stored = self._load()
            key = self._load_key(stored)
            status = self._status()
        if stored.protocol is None:
            raise AiWritingError("AI_NOT_CONFIGURED", "请先在 AI 写作设置里选择服务商")
        if not status["has_key"] and status["key_required"]:
            raise AiWritingError("AI_NO_KEY", "还没有填写密钥，请先在 AI 写作设置里填写")
        if not stored.confirmed:
            raise AiWritingError("AI_NOT_CONFIRMED", "请先在 AI 写作设置里确认文稿会发送给所选服务商")
        if status["request_url"] != expected_url or stored.model != expected_model:
            raise AiWritingError("AI_SETTINGS_CHANGED", "服务商设置已在别处更改，请核对发送对象后重试")
        return Connection(
            protocol=stored.protocol,
            base_url=stored.base_url,
            model=stored.model,
            max_output_tokens=stored.max_output_tokens,
            api_key=key,
        )
