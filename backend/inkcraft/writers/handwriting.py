"""What was written on a tablet so far, kept until the user puts it into a font or deletes it.

`data/font_builder/handwriting/<session_id>/session.json` plus one file per character, so that saving
a character stays quick however many there are.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
from pathlib import Path
import re
import shutil
import threading
from typing import Any
import uuid

logger = logging.getLogger(__name__)

FlatStrokes = list[list[int]]


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _write(path: Path, data: Any) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


class HandwritingStore:
    def __init__(self, root: Path) -> None:
        self.root = root
        self._lock = threading.RLock()

    def _dir(self, session_id: str) -> Path | None:
        return self.root / session_id if re.fullmatch(r"hws_[0-9a-f]{10}", session_id) else None

    def create(self, *, name: str, writer_id: str | None, chars: list[str], repeats: int) -> dict[str, Any]:
        """`writer_id` is the font to add to; None starts a new one called `name`."""
        session = {
            "session_id": f"hws_{uuid.uuid4().hex[:10]}",
            "name": name,
            "writer_id": writer_id,
            "chars": chars,
            "repeats": repeats,
            "created_at": _now(),
        }
        folder = self.root / session["session_id"]
        folder.mkdir(parents=True)
        _write(folder / "session.json", session)
        return session

    def get(self, session_id: str) -> dict[str, Any] | None:
        folder = self._dir(session_id)
        if folder is None:
            return None
        try:
            return json.loads((folder / "session.json").read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        except (OSError, ValueError) as exc:
            logger.warning("Ignoring unreadable handwriting %s: %s", session_id, exc)
            return None

    def list(self) -> list[dict[str, Any]]:
        """Newest first."""
        found = [s for p in self.root.glob("hws_*") if (s := self.get(p.name)) is not None]
        return sorted(found, key=lambda s: s["created_at"], reverse=True)

    def update(self, session_id: str, **changes: Any) -> dict[str, Any]:
        with self._lock:
            session = self.get(session_id)
            if session is None:
                raise KeyError(session_id)
            session.update(changes)
            _write(self.root / session_id / "session.json", session)
            return session

    def delete(self, session_id: str) -> bool:
        folder = self._dir(session_id)
        with self._lock:
            if folder is None or not folder.is_dir():
                return False
            shutil.rmtree(folder)
            return True

    def _sample(self, session_id: str, char: str) -> Path:
        return self.root / session_id / f"{ord(char):x}.char.json"

    def written(self, session_id: str) -> dict[str, int]:
        """How often each character has been written."""
        out = {}
        for path in (self.root / session_id).glob("*.char.json"):
            ch = chr(int(path.name.split(".")[0], 16))
            if samples := self.samples(session_id, ch):
                out[ch] = len(samples)
        return out

    def samples(self, session_id: str, char: str) -> list[FlatStrokes]:
        try:
            return json.loads(self._sample(session_id, char).read_text(encoding="utf-8"))
        except FileNotFoundError:
            return []
        except (OSError, ValueError) as exc:
            logger.warning("Ignoring unreadable character in %s: %s", session_id, exc)
            return []

    def save(self, session_id: str, char: str, samples: list[FlatStrokes]) -> None:
        """Replace what was written for `char`; an empty list takes it out."""
        with self._lock:
            if self.get(session_id) is None:
                raise KeyError(session_id)
            path = self._sample(session_id, char)
            if samples:
                _write(path, samples)
            else:
                path.unlink(missing_ok=True)
