"""Which phones may see the progress. Kept in memory only: closing the access forgets them all."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import hmac
import secrets
import threading
import time
from typing import Any
import uuid

CODE_TTL_S = 180.0
IDLE_TTL_S = 12 * 3600.0
MAX_DEVICES = 8


class PairingError(Exception):
    """The phone cannot be paired; the message is for the person holding it."""


@dataclass
class Device:
    device_id: str
    name: str
    token_hash: bytes
    paired_at: str
    last_seen: float


def _digest(secret: str) -> bytes:
    return hashlib.sha256(secret.encode("utf-8", "replace")).digest()


class Pairing:
    """One-time codes for the QR code, and the tokens that phones receive for them."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._code: tuple[bytes, float] | None = None
        self._devices: dict[str, Device] = {}

    def new_code(self) -> str:
        """A code for one phone. An earlier code that was not used stops working."""
        code = secrets.token_urlsafe(18)
        with self._lock:
            self._code = (_digest(code), self._clock() + CODE_TTL_S)
        return code

    def pair(self, code: str, name: str, old_token: str | None = None) -> str:
        """Exchange a code for a token. A phone that scans again replaces its earlier entry."""
        with self._lock:
            now = self._clock()
            if self._code is None or now >= self._code[1] or not hmac.compare_digest(self._code[0], _digest(code)):
                raise PairingError("二维码已失效，请在电脑上重新生成后再扫")
            self._drop_idle(now)
            previous = self._find(old_token) if old_token else None
            if previous is not None:
                del self._devices[previous.device_id]
            if len(self._devices) >= MAX_DEVICES:
                raise PairingError(f"最多配对 {MAX_DEVICES} 台手机，请先在电脑上移除不用的")
            self._code = None
            token = secrets.token_urlsafe(32)
            device = Device(
                device_id=f"ph_{uuid.uuid4().hex[:10]}",
                name=name,
                token_hash=_digest(token),
                paired_at=datetime.now(timezone.utc).isoformat(),
                last_seen=now,
            )
            self._devices[device.device_id] = device
            return token

    def authenticate(self, token: str) -> Device | None:
        with self._lock:
            now = self._clock()
            self._drop_idle(now)
            device = self._find(token)
            if device is not None:
                device.last_seen = now
            return device

    def remove(self, device_id: str) -> bool:
        with self._lock:
            return self._devices.pop(device_id, None) is not None

    def clear(self) -> None:
        with self._lock:
            self._code = None
            self._devices.clear()

    def devices(self) -> list[dict[str, Any]]:
        with self._lock:
            now = self._clock()
            self._drop_idle(now)
            return [
                {
                    "device_id": d.device_id,
                    "name": d.name,
                    "paired_at": d.paired_at,
                    "idle_s": round(now - d.last_seen, 1),
                }
                for d in self._devices.values()
            ]

    def _find(self, token: str) -> Device | None:
        digest = _digest(token)
        return next((d for d in self._devices.values() if hmac.compare_digest(d.token_hash, digest)), None)

    def _drop_idle(self, now: float) -> None:
        for device in list(self._devices.values()):
            if now - device.last_seen > IDLE_TTL_S:
                del self._devices[device.device_id]
