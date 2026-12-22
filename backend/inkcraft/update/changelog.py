"""Read the release notes that ship with the program, so they can be shown offline."""

from __future__ import annotations

from pathlib import Path
import re
from typing import Any

from inkcraft.update.bundle import is_newer, version_key

_HEADING_RE = re.compile(r"^## (\d+\.\d+\.\d+\S*?)(?:\s*[（(](\d{4}-\d{2}-\d{2})[）)])?\s*$", re.M)


def read_changelog(path: Path, *, current: str, since: str | None = None) -> list[dict[str, Any]]:
    """Versions up to ``current`` in ``CHANGELOG.md``, newest first; after ``since`` when given."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return []
    releases = []
    for match in _HEADING_RE.finditer(text):
        version = match[1]
        if version_key(version) is None or is_newer(version, current):
            continue
        if since is not None and not is_newer(version, since):
            continue
        end = re.search(r"^## ", text[match.end() :], re.M)
        body = text[match.end() : match.end() + end.start() if end else len(text)]
        releases.append(
            {
                "version": version,
                "published_at": match[2],
                "prerelease": "-" in version,
                "notes": body.strip(),
            }
        )
    releases.sort(key=lambda r: version_key(r["version"]) or (), reverse=True)
    return releases
