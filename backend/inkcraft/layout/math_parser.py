"""Recursive-descent LaTeX subset parser."""

from __future__ import annotations

import re

from inkcraft.layout.math_ast import (
    AccentNode,
    BigOpNode,
    BraceNode,
    CharNode,
    DelimitedNode,
    FracNode,
    MathNode,
    MatrixNode,
    RowNode,
    ScriptNode,
    SizedDelimNode,
    SpaceNode,
    SqrtNode,
    TextNode,
    Token,
    lex_latex,
)
from inkcraft.layout.math_symbols import (
    ACCENT_COMMANDS,
    BIG_OP_COMMANDS,
    BRACE_COMMANDS,
    DELIMITER_COMMANDS,
    DELIMITER_SIZES,
    FUNC_COMMANDS,
    GREEK_AND_SYMBOLS,
    IGNORED_SIZING_CMDS,
    LIMIT_FUNC_COMMANDS,
    SPACE_COMMANDS,
    AtomKind,
)

_DELIM_KINDS: dict[str, AtomKind] = {
    "(": "open", "[": "open", r"\{": "open",
    ")": "close", "]": "close", r"\}": "close",
    "|": "ord", "/": "ord",
}


def _raw_token_text(tok: Token) -> str:
    """Literal text of a token inside `\\text{...}`-like groups."""
    if tok.kind == "CMD":
        if tok.value in GREEK_AND_SYMBOLS:
            return GREEK_AND_SYMBOLS[tok.value][0]
        if tok.value in SPACE_COMMANDS:
            return " "
    return tok.value


def _parse_column_spec(spec: str) -> tuple[str, list[int]]:
    """Split an `array` column spec such as `l|cr` into alignments and rule positions."""
    align = ""
    vlines: list[int] = []
    for ch in re.sub(r"[@!<>]\{[^}]*\}", "", spec):
        if ch in "lcr":
            align += ch
        elif ch == "|" and len(align) not in vlines:
            vlines.append(len(align))
    return align, vlines


class _Parser:
    def __init__(self, tokens: list[Token]) -> None:
        self.tokens = tokens
        self.pos = 0
        self.n = len(tokens)

    def peek(self) -> Token | None:
        return self.tokens[self.pos] if self.pos < self.n else None

    def consume(self) -> Token | None:
        if self.pos >= self.n:
            return None
        tok = self.tokens[self.pos]
        self.pos += 1
        return tok

    def parse_row(self, stop_kinds: set[str] | None = None, stop_cmds: set[str] | None = None) -> RowNode:
        items: list[MathNode] = []
        while self.pos < self.n:
            tok = self.peek()
            if tok is None:
                break
            if stop_kinds and tok.kind in stop_kinds:
                break
            if stop_cmds and tok.kind == "CMD" and tok.value in stop_cmds:
                break
            node = self.parse_scripted()
            if node is not None:
                items.append(node)
        return RowNode(items=items)

    def parse_arg(self) -> MathNode:
        tok = self.peek()
        if tok is None:
            return RowNode()
        if tok.kind == "LBRACE":
            self.consume()
            row = self.parse_row(stop_kinds={"RBRACE"})
            nxt = self.peek()
            if nxt is not None and nxt.kind == "RBRACE":
                self.consume()
            return row
        atom = self.parse_atom()
        return atom if atom is not None else RowNode()

    def parse_raw_group_text(self) -> str:
        """Read `{...}` as literal text for `\\text{...}`, `\\mathrm{...}`, `\\begin{...}`."""
        tok = self.peek()
        if tok is None:
            return ""
        if tok.kind != "LBRACE":
            self.consume()
            return _raw_token_text(tok)
        self.consume()
        depth = 1
        parts: list[str] = []
        while self.pos < self.n and depth > 0:
            t = self.consume()
            if t is None:
                break
            if t.kind == "LBRACE":
                depth += 1
                parts.append("{")
            elif t.kind == "RBRACE":
                depth -= 1
                if depth > 0:
                    parts.append("}")
            else:
                parts.append(_raw_token_text(t))
        return "".join(parts)

    def parse_scripted(self) -> MathNode | None:
        base = self.parse_atom()
        if base is None:
            return None

        sub: MathNode | None = None
        sup: MathNode | None = None
        primes = 0
        limits: bool | None = None

        while self.pos < self.n:
            tok = self.peek()
            if tok is None:
                break
            if tok.kind == "PRIME":
                self.consume()
                primes += 1
            elif tok.kind == "SUB":
                self.consume()
                sub = self.parse_arg()
            elif tok.kind == "SUP":
                self.consume()
                sup = self.parse_arg()
            elif tok.kind == "CMD" and tok.value in {r"\limits", r"\nolimits"}:
                self.consume()
                limits = tok.value == r"\limits"
            else:
                break

        if primes > 0:
            prime_nodes: list[MathNode] = [CharNode("'", "ord", False) for _ in range(primes)]
            sup = RowNode(items=prime_nodes) if sup is None else RowNode(items=prime_nodes + [sup])

        if isinstance(base, BigOpNode):
            base.sub = sub if sub is not None else base.sub
            base.sup = sup if sup is not None else base.sup
            base.limits = limits
            return base

        if isinstance(base, BraceNode):
            # The label sits on the brace side; a script on the other side stays a script.
            if base.cmd == r"\overbrace":
                base.label, sup = sup, None
            else:
                base.label, sub = sub, None

        if sub is not None or sup is not None:
            return ScriptNode(base=base, sub=sub, sup=sup)
        return base

    def _parse_delim_token(self) -> str:
        tok = self.consume()
        return "." if tok is None else tok.value

    def _parse_sized_delim(self, size_em: float, suffix: str) -> MathNode | None:
        """Parse the delimiter after `\\big` etc.; a non-delimiter leaves the command without effect."""
        tok = self.peek()
        if tok is None or tok.kind in {"LBRACE", "RBRACE"}:
            return None
        if tok.value in DELIMITER_COMMANDS:
            delim, kind = DELIMITER_COMMANDS[tok.value]
        elif tok.value in _DELIM_KINDS:
            delim, kind = tok.value, _DELIM_KINDS[tok.value]
        else:
            return None
        self.consume()
        by_suffix: dict[str, AtomKind] = {"l": "open", "r": "close", "m": "rel"}
        return SizedDelimNode(delim=delim, size_em=size_em, kind=by_suffix.get(suffix, kind))

    def parse_atom(self) -> MathNode | None:
        tok = self.consume()
        if tok is None:
            return None

        if tok.kind == "LBRACE":
            row = self.parse_row(stop_kinds={"RBRACE"})
            nxt = self.peek()
            if nxt is not None and nxt.kind == "RBRACE":
                self.consume()
            return row

        if tok.kind == "RBRACE":
            return None

        if tok.kind in {"LBRACK", "RBRACK"}:
            return CharNode(tok.value, "open" if tok.kind == "LBRACK" else "close", False)

        if tok.kind == "CHAR":
            ch = tok.value
            if ch in "+-":
                return CharNode(ch, "bin", False)
            if ch in "=<>":
                return CharNode(ch, "rel", False)
            if ch in "([":
                return CharNode(ch, "open", False)
            if ch in ")]":
                return CharNode(ch, "close", False)
            if ch in ",;":
                return CharNode(ch, "punct", False)
            is_italic = ch.isalpha() and ord(ch) < 128
            return CharNode(ch, "ord", is_italic)

        if tok.kind == "CMD":
            cmd = tok.value
            if cmd in IGNORED_SIZING_CMDS:
                return None
            if cmd in DELIMITER_SIZES:
                return self._parse_sized_delim(DELIMITER_SIZES[cmd], cmd[-1])
            if cmd in DELIMITER_COMMANDS:
                delim, kind = DELIMITER_COMMANDS[cmd]
                return SizedDelimNode(delim=delim, size_em=1.0, kind=kind)
            if cmd in SPACE_COMMANDS:
                return SpaceNode(SPACE_COMMANDS[cmd])
            if cmd in {r"\frac", r"\dfrac", r"\tfrac"}:
                num = self.parse_arg()
                den = self.parse_arg()
                return FracNode(num=num, den=den)
            if cmd == r"\sqrt":
                deg: MathNode | None = None
                nxt = self.peek()
                if nxt is not None and nxt.kind == "LBRACK":
                    self.consume()
                    deg = self.parse_row(stop_kinds={"RBRACK"})
                    end_b = self.peek()
                    if end_b is not None and end_b.kind == "RBRACK":
                        self.consume()
                body = self.parse_arg()
                return SqrtNode(body=body, degree=deg)
            if cmd in BIG_OP_COMMANDS:
                return BigOpNode(cmd=cmd, text=cmd[1:] if cmd in LIMIT_FUNC_COMMANDS else None)
            if cmd == r"\left":
                ldelim = self._parse_delim_token()
                body = self.parse_row(stop_cmds={r"\right"})
                rdelim = "."
                nxt = self.peek()
                if nxt is not None and nxt.kind == "CMD" and nxt.value == r"\right":
                    self.consume()
                    rdelim = self._parse_delim_token()
                return DelimitedNode(left=ldelim, right=rdelim, body=body)
            if cmd == r"\right":
                return None
            if cmd == r"\begin":
                env = self.parse_raw_group_text().strip().rstrip("*")
                col_align = ""
                vlines: list[int] = []
                hlines: list[int] = []
                nxt_brace = self.peek()
                if env == "array" and nxt_brace is not None and nxt_brace.kind == "LBRACE":
                    col_align, vlines = _parse_column_spec(self.parse_raw_group_text())
                rows: list[list[MathNode]] = []
                cur_row: list[MathNode] = []
                while self.pos < self.n:
                    nxt = self.peek()
                    if not cur_row and nxt is not None and nxt.value == r"\hline":
                        self.consume()
                        hlines.append(len(rows))
                        continue
                    cell = self.parse_row(stop_kinds={"AMP", "NEWLINE"}, stop_cmds={r"\end"})
                    cur_row.append(cell)
                    nxt = self.peek()
                    if nxt is None:
                        break
                    if nxt.kind == "AMP":
                        self.consume()
                    elif nxt.kind == "NEWLINE":
                        self.consume()
                        rows.append(cur_row)
                        cur_row = []
                    elif nxt.kind == "CMD" and nxt.value == r"\end":
                        self.consume()
                        self.parse_raw_group_text()
                        break
                    else:
                        break
                if cur_row and not (
                    len(cur_row) == 1 and isinstance(cur_row[0], RowNode) and not cur_row[0].items
                ):
                    rows.append(cur_row)
                return MatrixNode(env=env, rows=rows, col_align=col_align, vlines=vlines, hlines=hlines)
            if cmd in ACCENT_COMMANDS:
                body = self.parse_arg()
                return AccentNode(cmd=cmd, body=body)
            if cmd in BRACE_COMMANDS:
                return BraceNode(cmd=cmd, body=self.parse_arg())
            if cmd in {r"\mathcal", r"\mathbb", r"\mathit", r"\boldsymbol"}:
                return self.parse_arg()
            if cmd in {r"\text", r"\textbf", r"\textit", r"\mathrm", r"\mathbf", r"\mbox"}:
                txt = self.parse_raw_group_text()
                return TextNode(text=txt, kind="ord")
            if cmd == r"\operatorname":
                return TextNode(text=self.parse_raw_group_text(), kind="op")
            if cmd == r"\operatorname*":
                return BigOpNode(cmd=cmd, text=self.parse_raw_group_text())
            if cmd in FUNC_COMMANDS:
                return TextNode(text=cmd[1:], kind="op")
            if cmd in GREEK_AND_SYMBOLS:
                ch, kind, italic = GREEK_AND_SYMBOLS[cmd]
                return CharNode(ch, kind, italic)
            return TextNode(text=cmd.lstrip("\\"), kind="ord")

        return None


def parse_latex(latex: str) -> RowNode:
    tokens = lex_latex(latex or "")
    return _Parser(tokens).parse_row()
