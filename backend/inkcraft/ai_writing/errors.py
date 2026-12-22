"""Readable errors, and removal of the API key from whatever a provider sends back."""

from __future__ import annotations

import re

MAX_DETAIL_CHARS = 300
# Providers often echo a key partly, e.g. "sk-ab***yz", so short pieces of it count as well
_PIECE = 5
# A key that a provider has already masked, and anything else that looks like a credential
_KEY_LIKE = re.compile(
    r"[\w\-.]*[*•…]{2,}[\w\-.]*"
    r"|\b(?:sk|pk|ak|key)[-_][\w\-.]{4,}"
    r"|\bbearer\s+\S+",
    re.IGNORECASE,
)


class AiWritingError(Exception):
    """A failure with a message for the user. Never holds the key, the prompt or the manuscript."""

    def __init__(self, code: str, message: str, detail: str | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.detail = detail


def redact(text: str, secret: str | None) -> str:
    """Remove ``secret``, every longer piece of it, and anything that looks like a key."""
    if secret:
        if len(secret) <= _PIECE:
            text = text.replace(secret, "[已隐藏]")
        else:
            pieces = {secret[i : i + _PIECE].lower() for i in range(len(secret) - _PIECE + 1)}
            lowered = text.lower()
            hidden = [False] * len(text)
            # lower() can change the length for a few letters; hide everything rather than misalign
            if len(lowered) != len(text):
                return "[已隐藏]"
            for i in range(len(text) - _PIECE + 1):
                if lowered[i : i + _PIECE] in pieces:
                    hidden[i : i + _PIECE] = [True] * _PIECE
            out: list[str] = []
            for i, char in enumerate(text):
                if not hidden[i]:
                    out.append(char)
                elif i == 0 or not hidden[i - 1]:
                    out.append("[已隐藏]")
            text = "".join(out)
    return _KEY_LIKE.sub("[已隐藏]", text)


def safe_detail(text: str, secret: str | None) -> str | None:
    """One short printable line of a provider's error message."""
    # Redact before shortening: a cut could leave a piece too short to recognise
    cleaned = redact(" ".join(text.split()), secret)
    cleaned = "".join(c for c in cleaned if c.isprintable()).strip()
    if len(cleaned) > MAX_DETAIL_CHARS:
        cleaned = cleaned[:MAX_DETAIL_CHARS] + "…"
    return cleaned or None
