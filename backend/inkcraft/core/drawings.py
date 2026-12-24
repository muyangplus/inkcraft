"""Signatures and small drawings that can be put on any page: `data/drawings/<drawing_id>.json`.

The id is derived from the lines, so what an id stands for never changes: layouts stay reproducible,
and adding the same drawing twice gives one entry.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import logging
from pathlib import Path
import re
from typing import Any, Literal

import numpy as np

from inkcraft.gcode.kinematics import rdp_simplify

logger = logging.getLogger(__name__)

SPAN = 1000.0  # the longer side of every stored drawing
MAX_STROKES = 3000
MAX_POINTS = 20_000
_TOLERANCE = 0.6
_DOT = 4.0  # length of the short line that stands for a dot

DrawingSource = Literal["drawn", "svg"]


@dataclass(frozen=True)
class Drawing:
    drawing_id: str
    name: str
    source: DrawingSource
    width: float
    height: float
    strokes: tuple[np.ndarray, ...]
    created_at: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "drawing_id": self.drawing_id,
            "name": self.name,
            "source": self.source,
            "width": self.width,
            "height": self.height,
            "strokes": [s.reshape(-1).tolist() for s in self.strokes],
            "created_at": self.created_at,
        }


def normalize(strokes: Sequence[np.ndarray]) -> tuple[list[np.ndarray], float, float]:
    """Crop to the ink, scale the longer side to `SPAN` and drop points a pen cannot show."""
    lines = [np.asarray(s, dtype=np.float64).reshape(-1, 2) for s in strokes]
    lines = [s for s in lines if len(s)]
    if not lines:
        raise ValueError("没有可以书写的线条")
    if len(lines) > MAX_STROKES:
        raise ValueError(f"最多 {MAX_STROKES} 笔，这个图形有 {len(lines)} 笔")
    pts = np.vstack(lines)
    lo, size = pts.min(axis=0), np.ptp(pts, axis=0)
    span = float(size.max())
    if not np.isfinite(span) or span < 1e-6:
        raise ValueError("图形太小，至少要有一条线")
    out = []
    for s in lines:
        s = (s - lo) * (SPAN / span)
        if np.ptp(s, axis=0).max() < _DOT:
            x, y = s[0]
            s = np.array([[x, y], [x + _DOT if x + _DOT <= SPAN else x - _DOT, y]])
        out.append(np.round(rdp_simplify(s, _TOLERANCE), 1))
    if sum(map(len, out)) > MAX_POINTS:
        raise ValueError("图形太复杂，请先在绘图软件里简化")
    width, height = (float(round(v * SPAN / span, 1)) for v in size)
    return out, width, height


class DrawingStore:
    def __init__(self, root: Path) -> None:
        self.root = root
        self._cache: dict[str, Drawing] = {}

    def _path(self, drawing_id: str) -> Path | None:
        return self.root / f"{drawing_id}.json" if re.fullmatch(r"drw_[0-9a-f]{16}", drawing_id) else None

    def get(self, drawing_id: str) -> Drawing | None:
        path = self._path(drawing_id)
        if path is None or not path.is_file():
            self._cache.pop(drawing_id, None)
            return None
        if drawing_id not in self._cache:
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
                strokes = tuple(np.array(s, dtype=np.float64).reshape(-1, 2) for s in raw.pop("strokes"))
                self._cache[drawing_id] = Drawing(**raw, strokes=strokes)
            except (OSError, ValueError, TypeError, KeyError) as exc:
                logger.warning("Ignoring unreadable drawing %s: %s", path.name, exc)
                return None
        return self._cache[drawing_id]

    def list(self) -> list[Drawing]:
        """Newest first."""
        found = [d for p in self.root.glob("drw_*.json") if (d := self.get(p.stem)) is not None]
        return sorted(found, key=lambda d: (d.created_at, d.drawing_id), reverse=True)

    def add(self, name: str, source: DrawingSource, strokes: Sequence[np.ndarray]) -> Drawing:
        """Raises ValueError, with a message for the user, if there is nothing usable in `strokes`."""
        lines, width, height = normalize(strokes)
        content = json.dumps([s.tolist() for s in lines]).encode()
        drawing_id = f"drw_{hashlib.sha256(content).hexdigest()[:16]}"
        existing = self.get(drawing_id)
        if existing is not None:
            return existing
        created = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        return self._save(Drawing(drawing_id, name, source, width, height, tuple(lines), created))

    def rename(self, drawing_id: str, name: str) -> Drawing | None:
        old = self.get(drawing_id)
        if old is None:
            return None
        return self._save(Drawing(**{**old.__dict__, "name": name}))

    def delete(self, drawing_id: str) -> bool:
        path = self._path(drawing_id)
        self._cache.pop(drawing_id, None)
        if path is None or not path.is_file():
            return False
        path.unlink()
        return True

    def _save(self, drawing: Drawing) -> Drawing:
        self.root.mkdir(parents=True, exist_ok=True)
        path = self._path(drawing.drawing_id)
        assert path is not None
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(drawing.to_dict(), ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
        self._cache[drawing.drawing_id] = drawing
        return drawing
