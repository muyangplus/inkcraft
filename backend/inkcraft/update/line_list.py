"""The list of download lines: which mirrors exist and how to measure them.

It is maintained on the project's website, and a copy is built in for when the website cannot be
reached. The list only says where to download from, never what: it is not signed.
"""

from __future__ import annotations

from collections.abc import Callable
import logging
from pathlib import Path
import threading
import time
from typing import Any

import httpx2

from inkcraft.update import lines
from inkcraft.update.bundle import read_json, write_json

logger = logging.getLogger(__name__)

LIST_URL = "https://www.muyangplus.top/dl/lines.json"
BUILT_IN = Path(__file__).with_name("lines.json")
REFRESH_INTERVAL_S = 6 * 3600.0
FETCH_TIMEOUT_S = 3.0


class LineList:
    def __init__(self, store: Path) -> None:
        self._store = store
        self._lock = threading.Lock()
        self._next_fetch = 0.0
        saved = read_json(store) or {}
        self._saved = str(saved.get("text") or "")
        self._etag = str(saved.get("etag") or "")
        self._current = lines.best(None, self._saved, BUILT_IN.read_text(encoding="utf-8"))

    def current(self) -> dict[str, Any]:
        with self._lock:
            return self._current

    def refresh(self, client: Callable[[float], httpx2.Client]) -> None:
        """Fetch the list unless that was tried recently. A failure leaves the one in use."""
        if time.monotonic() < self._next_fetch:
            return
        self._next_fetch = time.monotonic() + REFRESH_INTERVAL_S
        try:
            text, etag = self._fetch(client)
            fetched = lines.read(text)
        except (httpx2.HTTPError, ValueError) as exc:
            logger.info("Could not fetch the list of download lines: %s", exc)
            return
        with self._lock:
            self._current = fetched
        if (text, etag) != (self._saved, self._etag):
            self._saved, self._etag = text, etag
            write_json(self._store, {"etag": etag, "text": text})

    def _fetch(self, client: Callable[[float], httpx2.Client]) -> tuple[str, str]:
        headers = {"If-None-Match": self._etag} if self._etag and self._saved else {}
        deadline = time.monotonic() + FETCH_TIMEOUT_S
        with client(FETCH_TIMEOUT_S) as c, c.stream("GET", LIST_URL, headers=headers) as response:
            if response.status_code == 304 and headers:
                return self._saved, self._etag
            response.raise_for_status()
            body = b""
            for chunk in response.iter_bytes(16 * 1024):
                body += chunk
                if len(body) > lines.MOST:
                    raise ValueError("the list is too large")
                if time.monotonic() > deadline:
                    raise ValueError("the website is too slow")
            return body.decode("utf-8"), response.headers.get("etag", "")
