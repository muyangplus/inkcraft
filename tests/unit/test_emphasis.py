"""Emphasis (bold, underline, dots) from the document to the strokes."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import docx
from docx.enum.style import WD_STYLE_TYPE
import numpy as np
import pytest

from hwfont_sdk.reader import HwFontReader
from inkcraft.api.schemas import EmphasisConfig, LayoutConfig, PerturbConfig, TextConfig
from inkcraft.docparse.docir import DocBlock, DocInline, DocIR, MathInline, TextInline
from inkcraft.docparse.docx_parser import parse_docx
from inkcraft.docparse.inline_format import format_inlines, parse_inline_formatting
from inkcraft.docparse.markdown_codec import docir_to_markdown, markdown_to_docir
from inkcraft.docparse.service import parse_plain_text
from inkcraft.layout.composer import ComposedPage, compose_document
from inkcraft.layout.marks import retrace

ROOT = Path(__file__).resolve().parents[2]
CASES = json.loads((ROOT / "tests" / "golden" / "inline_format.json").read_text("utf-8"))
STILL = PerturbConfig(
    neatness=1.0, scale_jitter=0, slant_deg=0, baseline_wave_amp_mm=0, spacing_jitter=0, rotation_jitter_deg=0
)


def _inline(spec: Any) -> DocInline:
    if isinstance(spec, dict):
        return MathInline(latex=spec["latex"])
    text, flags, pinyin = [*spec, "", None][:3] if len(spec) == 1 else [*spec, None][:3]
    return TextInline(text=text, pinyin=pinyin, **dict.fromkeys(flags.split(), True))


def _styles(inlines: list[DocInline]) -> list[tuple[str, str]]:
    names = ("bold", "italic", "underline", "dots")
    return [
        (i.text, " ".join(n for n in names if getattr(i, n))) if isinstance(i, TextInline) else (i.t, "")
        for i in inlines
    ]


# -- markup (the same cases are read by frontend/src/components/editor/inlineFormat.test.ts) --------


@pytest.mark.parametrize("case", CASES, ids=lambda c: c["text"])
def test_markup_is_read_and_written_back(case: dict[str, Any]) -> None:
    inlines = [_inline(s) for s in case["inlines"]]
    assert parse_inline_formatting(case["text"]) == inlines
    assert parse_inline_formatting(format_inlines(inlines)) == inlines


def test_markdown_keeps_every_mark_of_a_document() -> None:
    marked = (
        "# **山**水\n\n一<u>二</u><em>三</em>**人**\n\n**(1) 山水**\n(2) 一日\n\n"
        "| <u>一</u> | **二** |\n| --- | --- |\n| 三 | 人 |"
    )
    base = parse_plain_text("", "一", "d")
    doc = markdown_to_docir(marked, base)
    again = markdown_to_docir(docir_to_markdown(doc), base)
    assert [b.type for b in doc.blocks] == ["heading", "paragraph", "list_item", "table"]
    for a, b in zip(doc.blocks, again.blocks, strict=True):
        assert a.inlines == b.inlines
    assert _styles(doc.blocks[2].inlines) == [("(1) 山水", "bold"), ("break", ""), ("(2) 一日", "")]
    first_row = [_styles(c.inlines) for c in doc.blocks[3].table.cells[:2]]
    assert first_row == [[("一", "underline")], [("二", "bold")]]
    assert [_styles(c.inlines) for c in again.blocks[3].table.cells[:2]] == first_row


# -- Word --------------------------------------------------------------------------------------------


def _parse_docx(document: Any, tmp_path: Path) -> list[DocBlock]:
    path = tmp_path / "a.docx"
    document.save(str(path))
    return parse_docx(path, doc_id="d").blocks


def _set(run: Any, name: str, val: str) -> None:
    props = run._r.get_or_add_rPr()
    props.append(props.makeelement(docx.oxml.ns.qn(name), {docx.oxml.ns.qn("w:val"): val}))


def test_word_emphasis_is_kept(tmp_path: Path) -> None:
    document = docx.Document()
    p = document.add_paragraph("一")
    p.add_run("二").bold = True
    p.add_run("三").underline = True
    _set(p.add_run("人"), "w:em", "dot")
    _set(p.add_run("山"), "w:u", "none")
    _set(p.add_run("水"), "w:em", "none")
    strong = document.styles.add_style("Key", WD_STYLE_TYPE.CHARACTER)
    strong.font.bold = True
    derived = document.styles.add_style("KeyLine", WD_STYLE_TYPE.CHARACTER)
    derived.base_style = strong
    derived.font.underline = True
    p.add_run("永", style="KeyLine")
    off = p.add_run("和", style="KeyLine")
    off.bold = False
    cell = document.add_table(rows=1, cols=1).cell(0, 0)
    cell.paragraphs[0].add_run("年").underline = True

    blocks = _parse_docx(document, tmp_path)
    assert _styles(blocks[0].inlines) == [
        ("一", ""), ("二", "bold"), ("三", "underline"), ("人", "dots"), ("山水", ""),
        ("永", "bold underline"), ("和", "underline"),
    ]  # fmt: skip
    table = next(b for b in blocks if b.type == "table").table
    assert _styles(table.cells[0].inlines) == [("年", "underline")]


# -- strokes -----------------------------------------------------------------------------------------


def _compose(text: str, vertical: bool = False, **emphasis: Any) -> ComposedPage:
    config = LayoutConfig(
        perturb=STILL,
        emphasis=EmphasisConfig(**emphasis),
        text=TextConfig(
            writing_direction="vertical" if vertical else "horizontal", first_line_indent_chars=0, align="left"
        ),
    )
    doc: DocIR = parse_plain_text("", text, "d")
    with HwFontReader(ROOT / "fonts" / "lin_kaishu.hwfont") as reader:
        return compose_document(doc, reader, config)[0]


def _strokes(page: ComposedPage) -> list[np.ndarray]:
    return [np.array(s.pts).reshape(-1, 2) for s in page.strokes]


@pytest.mark.parametrize("passes", [2, 3, 4])
def test_retraced_copies_lie_across_the_stroke_and_span_the_wanted_width(passes: int) -> None:
    line = np.array([[0.0, 0.0], [3.0, 0.0], [3.0, 0.0], [6.0, 0.0]])  # with a repeated point
    down = line[:, ::-1]
    config = EmphasisConfig(bold_passes=passes, bold_width_mm=0.4)
    for stroke, axis in ((line, 1), (down, 0)):
        copies = retrace([stroke], config)
        assert len(copies) == passes
        assert np.ptp([c[:, axis].mean() for c in copies]) == pytest.approx(0.4)
        assert all(np.allclose(c[:, 1 - axis], stroke[:, 1 - axis]) for c in copies)
    assert np.isfinite(retrace([np.zeros((3, 2))], config)).all()


@pytest.mark.parametrize("vertical", [False, True])
def test_bold_writes_each_stroke_again_without_moving_the_text(vertical: bool) -> None:
    plain = _strokes(_compose("山水一日", vertical))
    bold = _strokes(_compose("山**水**一日", vertical, bold_passes=3))
    water = len(_strokes(_compose("水", vertical)))
    assert len(bold) == len(plain) + 2 * water
    assert np.allclose(bold[-1], plain[-1], atol=0.02)
    assert len(_strokes(_compose("山**水**一日", vertical, bold=False))) == len(plain)


@pytest.mark.parametrize("vertical", [False, True])
def test_underline_is_one_line_beside_all_its_characters_and_blanks(vertical: bool) -> None:
    along, across = (1, 0) if vertical else (0, 1)
    plain = _strokes(_compose("一二 三人", vertical))
    page = _compose("<u>一二 三人</u>", vertical)
    marked = _strokes(page)
    assert len(marked) == len(plain) + 1
    [line] = [s for s in marked if not any(s.shape == p.shape and np.allclose(s, p, atol=0.02) for p in plain)]
    text = np.vstack(plain)
    assert line[:, along].min() <= text[:, along].min() and line[:, along].max() >= text[:, along].max()
    if vertical:
        assert line[:, across].max() < text[:, across].min()  # left of the column
    else:
        assert line[:, across].min() > text[:, across].max()
    assert len(_strokes(_compose("<u>一二 三人</u>", vertical, underline=False))) == len(plain)


def test_a_blank_to_fill_in_is_underlined_at_the_end_of_a_line() -> None:
    plain, marked = _strokes(_compose("一")), _strokes(_compose("一<u>        </u>"))
    assert len(marked) == len(plain) + 1
    assert np.ptp(marked[-1][:, 0]) > 10


@pytest.mark.parametrize("vertical", [False, True])
def test_dots_go_under_or_right_of_characters_but_not_of_punctuation(vertical: bool) -> None:
    plain = _strokes(_compose("山，水。", vertical))
    marked = _strokes(_compose("<em>山，水。</em>", vertical))
    dots = [s for s in marked if len(s) == 2 and max(np.ptp(s, axis=0)) < 1.0]
    assert len(dots) == len(marked) - len(plain) == 2
    assert len(_strokes(_compose("<em>山，水。</em>", vertical, dots=False))) == len(plain)


def test_marks_stay_on_the_page_when_the_text_fills_it() -> None:
    page = _compose("<u><em>" + "山水一日" * 200 + "</em></u>")
    pts = np.vstack(_strokes(page))
    assert pts[:, 1].max() <= page.height_mm - 22 + 0.011
    assert pts[:, 0].max() <= page.width_mm - 20 + 0.5


def test_emphasis_is_written_in_table_cells() -> None:
    table = "| {} | 水 |\n| --- | --- |\n| 三 | 人 |"
    plain = len(_strokes(_compose(table.format("山"))))
    assert len(_strokes(_compose(table.format("<u>山</u>")))) > plain
