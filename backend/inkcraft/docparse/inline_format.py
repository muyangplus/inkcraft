"""Inline emphasis markup of the editable Markdown: `**bold**`, `*italic*`, `<u>`, `<em>`, `<ruby>`.

`<em>` is the Chinese emphasis mark (着重号, a dot under each character); `<ruby>行<rt>háng</rt></ruby>`
fixes the pinyin of its characters. Mirrored by `frontend/src/components/editor/inlineFormat.ts`.
"""

from __future__ import annotations

from collections.abc import Sequence
import re

from inkcraft.docparse.docir import DocInline, MathInline, TextInline
from inkcraft.docparse.inline_math import split_inline_math

# Private-use characters stand in for formulas and escaped characters while the markup is parsed.
_MATH_BASE = 0xF0000
_ESCAPED = {"*": "\U000ffff0", "<": "\U000ffff1"}
_UNESCAPE = {ord(v): k for k, v in _ESCAPED.items()}
_ESCAPE_RE = re.compile(r"\\([*<])")
_MATH_MARK_RE = re.compile("([\U000f0000-\U000fff00])")

# A star next to a Latin letter or digit is more likely a multiplication sign than markup.
_STARS = r"(?<![A-Za-z0-9*]){0}(?=[^\s*]){1}(?<=[^\s*]){0}(?![A-Za-z0-9*])"
_MARKUP_RE = re.compile(
    "|".join(
        [
            r"<ruby>(?P<ruby>[^<]*)<rt>(?P<rt>[^<]*)</rt></ruby>",
            r"<(?P<tag>u|em|b|strong|i)>(?P<body>.*?)</(?P=tag)>",
            _STARS.format(r"\*\*\*", r"(?P<both>.+?)"),
            _STARS.format(r"\*\*", r"(?P<bold>.+?)"),
            _STARS.format(r"\*", r"(?P<italic>.+?)"),
        ]
    ),
    re.DOTALL,
)
_TAG_FLAGS = {"u": "underline", "em": "dots", "b": "bold", "strong": "bold", "i": "italic"}
_FLAGS = ("bold", "italic", "underline", "dots")


def text_style(inline: TextInline) -> dict[str, bool]:
    return {name: getattr(inline, name) for name in _FLAGS}


def merge_text(inlines: Sequence[DocInline]) -> list[DocInline]:
    """Join neighbouring text of the same style; text with its own pinyin stays separate."""
    out: list[DocInline] = []
    for inl in inlines:
        if isinstance(inl, TextInline):
            if not inl.text:
                continue
            last = out[-1] if out else None
            if (
                isinstance(last, TextInline)
                and last.pinyin is None
                and inl.pinyin is None
                and text_style(last) == text_style(inl)
            ):
                out[-1] = last.model_copy(update={"text": last.text + inl.text})
                continue
        out.append(inl)
    return out


def parse_inline_formatting(text: str) -> list[DocInline]:
    """Split editable text into formulas and styled text. Markup may span formulas and be nested."""
    if not text:
        return []
    math: list[MathInline] = []
    parts: list[str] = []
    for token in split_inline_math(text):
        if isinstance(token, MathInline):
            parts.append(chr(_MATH_BASE + len(math)))
            math.append(token)
        elif isinstance(token, TextInline):
            parts.append(_ESCAPE_RE.sub(lambda m: _ESCAPED[m.group(1)], token.text))
    out: list[DocInline] = []

    def emit(raw: str, style: dict[str, bool], pinyin: str | None = None) -> None:
        for piece in _MATH_MARK_RE.split(raw):
            if len(piece) == 1 and _MATH_BASE <= ord(piece) < _MATH_BASE + len(math):
                out.append(math[ord(piece) - _MATH_BASE])
            elif piece:
                out.append(TextInline(text=piece.translate(_UNESCAPE), pinyin=pinyin, **style))

    def walk(raw: str, style: dict[str, bool]) -> None:
        pos = 0
        for m in _MARKUP_RE.finditer(raw):
            emit(raw[pos : m.start()], style)
            pos = m.end()
            if m["ruby"] is not None:
                emit(m["ruby"], style, " ".join(m["rt"].split()) or None)
            elif m["tag"] is not None:
                walk(m["body"], {**style, _TAG_FLAGS[m["tag"]]: True})
            elif m["both"] is not None:
                walk(m["both"], {**style, "bold": True, "italic": True})
            elif m["bold"] is not None:
                walk(m["bold"], {**style, "bold": True})
            else:
                walk(m["italic"], {**style, "italic": True})
        emit(raw[pos:], style)

    walk("".join(parts), dict.fromkeys(_FLAGS, False))
    return merge_text(out)


def _wrap(inline: TextInline, *, tags: bool) -> str:
    text = inline.text
    if tags:
        text = re.sub(r"([*<])", r"\\\1", text)
    if inline.pinyin:
        text = f"<ruby>{text}<rt>{inline.pinyin}</rt></ruby>"
    if inline.dots:
        text = f"<em>{text}</em>"
    if inline.underline:
        text = f"<u>{text}</u>"
    if tags:
        if inline.italic:
            text = f"<i>{text}</i>"
        if inline.bold:
            text = f"<b>{text}</b>"
    elif inline.bold or inline.italic:
        stars = "*" * (2 * inline.bold + inline.italic)
        text = f"{stars}{text}{stars}"
    return text


def format_inlines(inlines: Sequence[DocInline]) -> str:
    """Inverse of `parse_inline_formatting` for inlines without breaks.

    Plain Markdown stars are used where they read back the same; otherwise tags and escapes.
    """
    # Bold or italic blanks look like plain ones, and stars around them would not be markup.
    wanted = merge_text(
        [
            i.model_copy(update={"bold": False, "italic": False})
            if isinstance(i, TextInline) and not i.text.strip()
            else i
            for i in inlines
        ]
    )
    text = ""
    for tags in (False, True):
        text = "".join(
            f"${i.latex}$" if isinstance(i, MathInline) else _wrap(i, tags=tags) if isinstance(i, TextInline) else ""
            for i in wanted
        )
        if parse_inline_formatting(text) == wanted:
            break
    return text


def restyle_text(tokens: Sequence[DocInline], runs: Sequence[TextInline]) -> list[DocInline]:
    """Give `tokens`, cut out of the joined text of `runs`, the style each character had there.

    Text rewritten on the way (into formulas, for example) is skipped.
    """
    source = "".join(r.text for r in runs)
    ends: list[int] = []
    for run in runs:
        ends.append((ends[-1] if ends else 0) + len(run.text))
    out: list[DocInline] = []
    pos = 0
    for token in tokens:
        start = source.find(token.text, pos) if isinstance(token, TextInline) else -1
        if not isinstance(token, TextInline) or start < 0:
            out.append(token)
            continue
        pos = start + len(token.text)
        for run, end in zip(runs, ends):
            begin = end - len(run.text)
            piece = source[max(start, begin) : min(pos, end)] if begin < pos and end > start else ""
            if piece:
                out.append(run.model_copy(update={"text": piece}))
    return merge_text(out)


__all__ = ["format_inlines", "merge_text", "parse_inline_formatting", "restyle_text", "text_style"]
