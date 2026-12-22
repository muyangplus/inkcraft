"""Previews of generated characters, kept until the user puts them into the font or lets them go.

One JSON file per preview below `data/font_builder/autofill/`; only the latest few are kept.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
from pathlib import Path
import re
import threading
from typing import Any
import uuid

logger = logging.getLogger(__name__)

KEEP_PREVIEWS = 3


class AutofillPreviews:
    def __init__(self, root: Path) -> None:
        self.root = root
        # Held while characters are being generated: one run at a time
        self.busy = threading.Lock()

    def _path(self, preview_id: str) -> Path:
        return self.root / f"{preview_id}.json"

    def save(self, data: dict[str, Any]) -> str:
        self.root.mkdir(parents=True, exist_ok=True)
        preview_id = f"af_{uuid.uuid4().hex[:10]}"
        path = self._path(preview_id)
        tmp = path.with_suffix(".tmp")
        created = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        tmp.write_text(
            json.dumps({**data, "preview_id": preview_id, "created_at": created}, ensure_ascii=False),
            encoding="utf-8",
        )
        tmp.replace(path)
        previews = sorted(self.root.glob("*.json"), key=lambda p: p.stat().st_mtime_ns, reverse=True)
        for old in previews[KEEP_PREVIEWS:]:
            old.unlink(missing_ok=True)
        return preview_id

    def load(self, preview_id: str) -> dict[str, Any] | None:
        if not re.fullmatch(r"af_[0-9a-f]{10}", preview_id):
            return None
        try:
            return json.loads(self._path(preview_id).read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        except (OSError, ValueError) as exc:
            logger.warning("Ignoring unreadable preview %s: %s", preview_id, exc)
            return None

    def discard(self, preview_id: str) -> None:
        self._path(preview_id).unlink(missing_ok=True)
