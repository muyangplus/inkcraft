"""Read the lines of an SVG drawing as pen strokes.

Only outlines matter to a pen: colours, widths and fills are dropped, and a filled shape is written as
its outline. Text needs a font this program does not have, so it is counted but not converted.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
import math
import re

from lxml import etree
import numpy as np

MAX_RAW_POINTS = 400_000
# Counted each time <use> repeats them: nested references multiply without adding a single point
MAX_ELEMENTS = 100_000
_MAX_DEPTH = 60  # of nested groups and <use>
_CURVE_STEPS = 32

_NUMBER = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"
_NUMBER_RE = re.compile(_NUMBER)
_LENGTH_RE = re.compile(rf"\s*({_NUMBER})\s*(px|pt|pc|mm|cm|in|%)?\s*$")
_PX_PER = {None: 1.0, "px": 1.0, "pt": 4 / 3, "pc": 16.0, "mm": 96 / 25.4, "cm": 96 / 2.54, "in": 96.0}
_TRANSFORM_RE = re.compile(r"(matrix|translate|scale|rotate|skewX|skewY)\s*\(([^)]*)\)")
_CSS_RULE_RE = re.compile(r"([^{}]+)\{([^{}]*)\}")
_ARGS = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "T": 2, "A": 7, "Z": 0}

_INHERITED = ("fill", "stroke", "visibility")
_GROUPS = {"svg", "g", "a", "switch"}
_WHITE = {"white", "#fff", "#ffffff", "rgb(255,255,255)"}


class SvgError(ValueError):
    """The file cannot be used; the message is for the user."""


@dataclass
class SvgLines:
    strokes: list[np.ndarray] = field(default_factory=list)
    filled: int = 0  # shapes without a line of their own: only their outline is written
    texts: int = 0  # left out


def read_svg(data: bytes) -> SvgLines:
    """The lines of an SVG file in drawing order, in its own units with y pointing down."""
    # Entities and external files stay unread: a drawing does not need them
    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, huge_tree=False)
    try:
        root = etree.fromstring(data, parser)
    except (etree.XMLSyntaxError, ValueError) as exc:
        raise SvgError("不是有效的 SVG 文件") from exc
    if _name(root) != "svg":
        raise SvgError("不是有效的 SVG 文件")
    return _Reader(root).read()


def _name(el: etree._Element) -> str:
    return etree.QName(el).localname if isinstance(el.tag, str) else ""


def _length(raw: str | None, default: float = 0.0) -> float:
    match = _LENGTH_RE.match(raw or "")
    if match is None or match[2] == "%":
        return default
    return float(match[1]) * _PX_PER[match[2]]


def _numbers(raw: str | None) -> list[float]:
    return [float(n) for n in _NUMBER_RE.findall(raw or "")]


def _declarations(raw: str | None) -> dict[str, str]:
    pairs = (part.split(":", 1) for part in (raw or "").split(";") if ":" in part)
    return {k.strip().lower(): v.replace("!important", "").strip().lower() for k, v in pairs}


def _transform(raw: str | None) -> np.ndarray:
    m = np.eye(3)
    for kind, args in _TRANSFORM_RE.findall(raw or ""):
        v = _numbers(args)
        t = np.eye(3)
        if kind == "matrix" and len(v) == 6:
            t[:2] = [[v[0], v[2], v[4]], [v[1], v[3], v[5]]]
        elif kind == "translate" and v:
            t[0, 2], t[1, 2] = v[0], v[1] if len(v) > 1 else 0.0
        elif kind == "scale" and v:
            t[0, 0], t[1, 1] = v[0], v[1] if len(v) > 1 else v[0]
        elif kind == "rotate" and v:
            a = math.radians(v[0])
            cx, cy = v[1:3] if len(v) >= 3 else (0.0, 0.0)
            c, s = math.cos(a), math.sin(a)
            t[:2] = [[c, -s, cx - c * cx + s * cy], [s, c, cy - s * cx - c * cy]]
        elif kind == "skewX" and v:
            t[0, 1] = math.tan(math.radians(v[0]))
        elif kind == "skewY" and v:
            t[1, 0] = math.tan(math.radians(v[0]))
        m = m @ t
    return m


class _Reader:
    def __init__(self, root: etree._Element) -> None:
        self.root = root
        self.ids = {el.get("id"): el for el in root.iter(etree.Element) if el.get("id")}
        self.css: list[tuple[str, dict[str, str]]] = []
        for el in root.iter(etree.Element):
            if _name(el) == "style":
                text = re.sub(r"/\*.*?\*/", "", "".join(el.itertext()), flags=re.S)
                for selectors, body in _CSS_RULE_RE.findall(text):
                    rule = _declarations(body)
                    self.css += [(s.strip(), rule) for s in selectors.split(",")]
        self.out = SvgLines()
        self.points = 0
        self.elements = 0

    def read(self) -> SvgLines:
        self._walk(self.root, np.eye(3), {}, 0)
        return self.out

    def _style(self, el: etree._Element) -> dict[str, str]:
        """What is set on the element itself; of CSS selectors, only a tag, a class or an id."""
        style = {k: el.get(k, "").strip().lower() for k in (*_INHERITED, "display") if el.get(k)}
        names = {_name(el), "*", f"#{el.get('id')}", *(f".{c}" for c in (el.get("class") or "").split())}
        for selector, rule in self.css:
            if selector in names:
                style.update(rule)
        style.update(_declarations(el.get("style")))
        return style

    def _walk(self, el: etree._Element, m: np.ndarray, inherited: dict[str, str], depth: int) -> None:
        name = _name(el)
        if depth > _MAX_DEPTH:
            raise SvgError("SVG 的分组或引用嵌套太深")
        self.elements += 1
        if self.elements > MAX_ELEMENTS:
            raise SvgError("图形太复杂，请先在绘图软件里简化")
        own = self._style(el)
        if own.get("display") == "none":
            return
        style = {**inherited, **{k: own[k] for k in _INHERITED if own.get(k, "inherit") != "inherit"}}
        m = m @ _transform(el.get("transform"))
        if name in _GROUPS or (name == "symbol" and depth > 0):
            for child in el:
                if _name(child) != "symbol":
                    self._walk(child, m, style, depth + 1)
        elif name == "use":
            href = el.get("href") or el.get("{http://www.w3.org/1999/xlink}href") or ""
            target = self.ids.get(href[1:]) if href.startswith("#") else None
            if target is not None:
                move = np.eye(3)
                move[0, 2], move[1, 2] = _length(el.get("x")), _length(el.get("y"))
                self._walk(target, m @ move, style, depth + 1)
        elif name == "text":
            self.out.texts += 1
        elif (lines := _shape(el, name)) is not None:
            self._add(lines, m, style)

    def _add(self, lines: Iterator[np.ndarray], m: np.ndarray, style: dict[str, str]) -> None:
        if style.get("visibility") in ("hidden", "collapse"):
            return
        fill = style.get("fill", "black").replace(" ", "")
        if style.get("stroke", "none") in ("none", "transparent"):
            # Nothing to see, or a white background
            if fill in ("none", "transparent") or fill in _WHITE:
                return
            self.out.filled += 1
        for line in lines:
            self.points += len(line)
            if self.points > MAX_RAW_POINTS:
                raise SvgError("图形太复杂，请先在绘图软件里简化")
            pts = line @ m[:2, :2].T + m[:2, 2]
            if not np.isfinite(pts).all():
                raise SvgError("SVG 里有无效的坐标")
            self.out.strokes.append(pts)


def _shape(el: etree._Element, name: str) -> Iterator[np.ndarray] | None:
    if name == "path":
        return _path(el.get("d") or "")
    if name == "line":
        ends = [[_length(el.get(f"x{i}")), _length(el.get(f"y{i}"))] for i in (1, 2)]
        return iter([np.array(ends)])
    if name in ("polyline", "polygon"):
        v = _numbers(el.get("points"))
        pts = np.array(v[: len(v) // 2 * 2]).reshape(-1, 2)
        if len(pts) < 2:
            return iter([])
        return iter([np.vstack([pts, pts[:1]]) if name == "polygon" else pts])
    if name == "rect":
        x, y, w, h = (_length(el.get(k)) for k in ("x", "y", "width", "height"))
        if w <= 0 or h <= 0:
            return iter([])
        rx = _length(el.get("rx"), -1.0)
        ry = _length(el.get("ry"), -1.0)
        rx, ry = rx if rx >= 0 else max(ry, 0.0), ry if ry >= 0 else max(rx, 0.0)
        rx, ry = min(rx, w / 2), min(ry, h / 2)
        if rx <= 0 or ry <= 0:
            return iter([np.array([[x, y], [x + w, y], [x + w, y + h], [x, y + h], [x, y]])])
        corners = ((x + w - rx, y + ry, -90), (x + w - rx, y + h - ry, 0), (x + rx, y + h - ry, 90), (x + rx, y + ry, 180))
        arcs = [_ellipse(cx, cy, rx, ry, a, a + 90, 12) for cx, cy, a in corners]
        return iter([np.vstack([*arcs, arcs[0][:1]])])
    if name in ("circle", "ellipse"):
        r = _length(el.get("r"))
        rx, ry = (r, r) if name == "circle" else (_length(el.get("rx")), _length(el.get("ry")))
        if rx <= 0 or ry <= 0:
            return iter([])
        return iter([_ellipse(_length(el.get("cx")), _length(el.get("cy")), rx, ry, 0, 360, 96)])
    return None


def _ellipse(cx: float, cy: float, rx: float, ry: float, start: float, end: float, steps: int) -> np.ndarray:
    a = np.radians(np.linspace(start, end, steps + 1))
    return np.column_stack([cx + rx * np.cos(a), cy + ry * np.sin(a)])


def _path_commands(d: str) -> Iterator[tuple[str, list[float]]]:
    """Commands with exactly the arguments of one repetition. A faulty rest is ignored, as browsers do."""
    pos, cmd = 0, ""
    separators = re.compile(r"[\s,]*")
    while True:
        pos = separators.match(d, pos).end()  # type: ignore[union-attr]
        if pos >= len(d):
            return
        if d[pos].isalpha():
            cmd = d[pos]
            pos += 1
            if cmd.upper() not in _ARGS:
                return
            if cmd.upper() == "Z":
                yield cmd, []
                continue
        elif not cmd or cmd.upper() == "Z":
            return
        args: list[float] = []
        for i in range(_ARGS[cmd.upper()]):
            pos = separators.match(d, pos).end()  # type: ignore[union-attr]
            if cmd.upper() == "A" and i in (3, 4):  # flags may stick to the next number: "a5 5 0 0110 0"
                if d[pos : pos + 1] not in ("0", "1"):
                    return
                args.append(float(d[pos]))
                pos += 1
                continue
            match = _NUMBER_RE.match(d, pos)
            if match is None:
                return
            args.append(float(match[0]))
            pos = match.end()
        yield cmd, args
        cmd = {"M": "L", "m": "l"}.get(cmd, cmd)


def _path(d: str) -> Iterator[np.ndarray]:
    pen = start = np.zeros(2)
    line: list[np.ndarray] = []
    control: tuple[str, np.ndarray] | None = None  # of the previous curve, for S and T
    t = np.linspace(0, 1, _CURVE_STEPS + 1)[1:, None]
    for cmd, args in _path_commands(d):
        kind = cmd.upper()
        base = pen if cmd.islower() else np.zeros(2)
        previous, control = control, None
        if kind == "M":
            if len(line) > 1:
                yield np.vstack(line)
            pen = start = base + args
            line = [pen[None]]
            continue
        if not line:
            line = [pen[None]]  # drawing goes on after Z
        if kind == "Z":
            line.append(start[None])
            yield np.vstack(line)
            pen, line = start, []
            continue
        if kind == "H":
            end = np.array([base[0] + args[0], pen[1]])
        elif kind == "V":
            end = np.array([pen[0], base[1] + args[0]])
        else:
            end = base + args[-2:]
        if kind in "CS":
            c2 = base + args[-4:-2]
            if kind == "C":
                c1 = base + args[:2]
            else:
                c1 = 2 * pen - previous[1] if previous is not None and previous[0] == "C" else pen
            line.append((1 - t) ** 3 * pen + 3 * (1 - t) ** 2 * t * c1 + 3 * (1 - t) * t**2 * c2 + t**3 * end)
            control = ("C", c2)
        elif kind in "QT":
            if kind == "Q":
                c = base + args[:2]
            else:
                c = 2 * pen - previous[1] if previous is not None and previous[0] == "Q" else pen
            line.append((1 - t) ** 2 * pen + 2 * (1 - t) * t * c + t**2 * end)
            control = ("Q", c)
        elif kind == "A":
            line.append(_arc(pen, end, *args[:5]))
        else:
            line.append(end[None])
        pen = end
    if len(line) > 1:
        yield np.vstack(line)


def _arc(p0: np.ndarray, p1: np.ndarray, rx: float, ry: float, turn: float, large: float, sweep: float) -> np.ndarray:
    """Elliptical arc by its end points (SVG 2, appendix B.2.4), without the first point."""
    rx, ry = abs(rx), abs(ry)
    if rx < 1e-9 or ry < 1e-9 or np.allclose(p0, p1):
        return p1[None]
    c, s = math.cos(math.radians(turn)), math.sin(math.radians(turn))
    rot = np.array([[c, -s], [s, c]])
    x, y = rot.T @ ((p0 - p1) / 2)
    grow = (x / rx) ** 2 + (y / ry) ** 2
    if grow > 1:
        rx, ry = rx * math.sqrt(grow), ry * math.sqrt(grow)
    den = (rx * y) ** 2 + (ry * x) ** 2
    k = math.sqrt(max(0.0, ((rx * ry) ** 2 - den) / den)) * (-1 if large == sweep else 1)
    cx, cy = k * rx * y / ry, -k * ry * x / rx
    a0 = math.atan2((y - cy) / ry, (x - cx) / rx)
    a1 = math.atan2((-y - cy) / ry, (-x - cx) / rx)
    delta = (a1 - a0) % (2 * math.pi)
    if not sweep:
        delta -= 2 * math.pi
    a = a0 + delta * np.linspace(0, 1, max(8, math.ceil(abs(delta) / math.radians(4))) + 1)[1:]
    pts = np.column_stack([cx + rx * np.cos(a), cy + ry * np.sin(a)]) @ rot.T + (p0 + p1) / 2
    pts[-1] = p1
    return pts
