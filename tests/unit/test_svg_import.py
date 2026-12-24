"""Reading line art from SVG files."""

from __future__ import annotations

import numpy as np
import pytest

from inkcraft.layout.svg_import import SvgError, SvgLines, read_svg


def _svg(body: str, attrs: str = 'fill="none" stroke="black"') -> SvgLines:
    return read_svg(f'<svg xmlns="http://www.w3.org/2000/svg" {attrs}>{body}</svg>'.encode())


def _line(body: str) -> np.ndarray:
    strokes = _svg(body).strokes
    assert len(strokes) == 1
    return strokes[0]


def test_straight_path_commands_and_repeated_arguments() -> None:
    pts = _line('<path d="M10 10 20 10 l0 5 h-5 v-2 H3 V1"/>')
    assert pts.tolist() == [[10, 10], [20, 10], [20, 15], [15, 15], [15, 13], [3, 13], [3, 1]]


def test_closing_a_path_and_going_on_from_its_start() -> None:
    first, second = _svg('<path d="M0 0h10v10zl-5 -5M50 50h1"/>').strokes[:2]
    assert first.tolist() == [[0, 0], [10, 0], [10, 10], [0, 0]]
    assert second.tolist() == [[0, 0], [-5, -5]]


@pytest.mark.parametrize(
    ("d", "middle", "end"),
    [
        ("M0 0C0 10 10 10 10 0", (5, 7.5), (10, 0)),
        ("M0 0Q5 10 10 0", (5, 5), (10, 0)),
        ("M0 0A5 5 0 0 1 10 0", (5, -5), (10, 0)),
        ("M0 0a5 5 0 0010 0", (5, 5), (10, 0)),  # flags run together
        ("M0 0A1 1 0 0 1 10 0", (5, -5), (10, 0)),  # radius too small: enlarged
    ],
)
def test_curves(d: str, middle: tuple[float, float], end: tuple[float, float]) -> None:
    pts = _line(f'<path d="{d}"/>')
    assert np.hypot(*(pts - middle).T).min() < 0.2  # half the distance between two points
    np.testing.assert_allclose(pts[-1], end, atol=1e-9)


def test_smooth_curves_mirror_the_previous_control_point() -> None:
    smooth = _line('<path d="M0 0C0 10 10 10 10 0S20 -10 20 0"/>')
    spelled_out = _line('<path d="M0 0C0 10 10 10 10 0C10 -10 20 -10 20 0"/>')
    np.testing.assert_allclose(smooth, spelled_out)
    np.testing.assert_allclose(
        _line('<path d="M0 0Q5 10 10 0T20 0"/>'), _line('<path d="M0 0Q5 10 10 0Q15 -10 20 0"/>')
    )


def test_basic_shapes() -> None:
    lines = _svg(
        '<line x1="0" y1="0" x2="5" y2="5"/><polyline points="0,0 1,1 2,0"/><polygon points="0,0 1,1 2,0"/>'
        '<rect x="1" y="1" width="4" height="2"/><rect width="10" height="10" rx="2"/><circle cx="5" cy="5" r="5"/>'
        '<ellipse cx="0" cy="0" rx="4" ry="2"/><rect width="0" height="5"/>'
    ).strokes
    assert [len(s) for s in lines[:4]] == [2, 3, 4, 5]
    for closed in lines[2:]:
        np.testing.assert_allclose(closed[0], closed[-1], atol=1e-9)
    assert len(lines) == 7
    np.testing.assert_allclose([lines[5].min(axis=0), lines[5].max(axis=0)], [[0, 0], [10, 10]], atol=1e-9)


def test_transforms_apply_from_the_inside_out() -> None:
    pts = _line('<g transform="translate(100,0) rotate(90)"><path transform="scale(2)" d="M0 0L10 0"/></g>')
    np.testing.assert_allclose(pts, [[100, 0], [100, 20]], atol=1e-9)
    around = _line('<path transform="rotate(180 5 5)" d="M0 0L10 0"/>')
    np.testing.assert_allclose(around, [[10, 10], [0, 10]], atol=1e-9)


def test_only_what_can_be_seen_is_written() -> None:
    lines = _svg(
        '<style>/* x */ .gone, #off { display: none } .plain{fill:none;stroke:none}</style>'
        '<path class="gone" d="M0 0L9 9"/><path id="off" d="M0 0L9 9"/><path class="plain" d="M0 0L9 9"/>'
        '<path style="display:none" d="M0 0L9 9"/><g visibility="hidden"><path d="M0 0L9 9"/></g>'
        '<defs><path id="p" d="M0 0L1 0"/></defs><clipPath><path d="M0 0L9 9"/></clipPath>'
        '<use href="#p" x="5"/>'
        '<use xmlns:xlink="http://www.w3.org/1999/xlink" xlink:href="#p" y="7"/>'
    )
    assert [s.tolist() for s in lines.strokes] == [[[5, 0], [6, 0]], [[0, 7], [1, 7]]]


def test_fills_become_outlines_but_a_white_background_does_not() -> None:
    lines = _svg('<rect width="50" height="50" fill="#FFF"/><path d="M0 0H9V9Z"/><text>签名</text>', attrs="")
    assert len(lines.strokes) == 1
    assert (lines.filled, lines.texts) == (1, 1)


@pytest.mark.parametrize("data", [b"", b"not xml", b"<html/>", b"\x89PNG"])
def test_other_files_are_refused(data: bytes) -> None:
    with pytest.raises(SvgError, match="不是有效的 SVG"):
        read_svg(data)


def test_hostile_files_do_no_harm(tmp_path) -> None:
    secret = tmp_path / "secret"
    secret.write_text("M0 0L5 5")
    lines = read_svg(
        f'<!DOCTYPE svg [<!ENTITY x SYSTEM "{secret.as_uri()}">]>'
        '<svg xmlns="http://www.w3.org/2000/svg" stroke="black"><g>&x;</g><path d="M0 0L1 1"/></svg>'.encode()
    )
    assert len(lines.strokes) == 1
    with pytest.raises(SvgError, match="嵌套太深"):
        _svg('<g id="a"><use href="#a"/></g>')
    bomb = "".join(f'<g id="g{i}">{f"""<use href="#g{i + 1}"/>""" * 10}</g>' for i in range(9))
    with pytest.raises(SvgError, match="太复杂"):
        _svg(f'<defs>{bomb}<circle id="g9" r="5"/></defs><use href="#g0"/>')


def test_nested_references_that_draw_nothing_are_refused_too() -> None:
    bomb = "".join(f'<g id="g{i}">{f"""<use href="#g{i + 1}"/>""" * 10}</g>' for i in range(20))
    with pytest.raises(SvgError, match="太复杂"):
        _svg(f'<defs>{bomb}<g id="g20"/></defs><use href="#g0"/>')
