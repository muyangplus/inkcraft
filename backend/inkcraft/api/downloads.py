"""Headers of responses the browser saves as a file."""

from __future__ import annotations

from urllib.parse import quote


def attachment_header(filename: str, ascii_fallback: str) -> str:
    """RFC 6266 attachment header; HTTP headers cannot carry raw non-Latin-1 names."""
    return f"attachment; filename=\"{ascii_fallback}\"; filename*=UTF-8''{quote(filename, safe='')}"
