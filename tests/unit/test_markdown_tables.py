"""Tables survive being edited as Markdown text."""

from __future__ import annotations

from inkcraft.docparse.docir import (
    BreakInline,
    DocBlock,
    DocIR,
    DocPageInfo,
    DocSource,
    MathInline,
    TableCell,
    TableData,
    TextInline,
)
from inkcraft.docparse.markdown_codec import docir_to_markdown, markdown_to_docir
from inkcraft.docparse.service import parse_plain_text


def _text(text: str) -> list[TextInline]:
    return [TextInline(text=text)]


def _doc() -> DocIR:
    table = TableData(
        rows=3,
        cols=2,
        col_widths_mm=[30.0, 140.0],
        cells=[
            TableCell(r=0, c=0, cs=2, inlines=_text("合并表头")),
            TableCell(r=1, c=0, rs=2, inlines=_text("甲|乙")),
            TableCell(r=1, c=1, inlines=[MathInline(latex=r"|x| + \|v\|")]),
            TableCell(r=2, c=1, inlines=[*_text("上"), BreakInline(), *_text("下")]),
        ],
    )
    return DocIR(
        doc_id="doc",
        source=DocSource(type="text", filename="a.txt", sha256="", parser="test"),
        pages=[DocPageInfo(page_index=0, width_mm=210.0, height_mm=297.0)],
        blocks=[DocBlock(block_id="t1", page_index=0, type="table", reading_order=0, table=table)],
    )


def _cells(table: TableData | None) -> list[dict]:
    assert table is not None
    return [c.model_dump() for c in sorted(table.cells, key=lambda c: (c.r, c.c))]


def test_a_table_comes_back_unchanged() -> None:
    doc = _doc()
    back = markdown_to_docir(docir_to_markdown(doc), doc).blocks[0]
    assert back.block_id == "t1"
    assert back.table is not None and back.table.col_widths_mm == [30.0, 140.0]
    assert _cells(back.table) == _cells(doc.blocks[0].table)


def test_correcting_a_word_keeps_the_merged_cells() -> None:
    doc = _doc()
    edited = docir_to_markdown(doc).replace("合并表头", "新表头")
    table = markdown_to_docir(edited, doc).blocks[0].table
    assert table is not None and table.cells[0].cs == 2
    assert table.cells[0].inlines == _text("新表头")


def test_text_typed_into_a_merged_cell_is_not_hidden() -> None:
    doc = _doc()
    edited = docir_to_markdown(doc).replace("| 合并表头 |  |", "| 左 | 右 |")
    table = markdown_to_docir(edited, doc).blocks[0].table
    assert table is not None
    assert [(c.cs, c.inlines) for c in table.cells if c.r == 0] == [(1, _text("左")), (1, _text("右"))]


def test_a_new_column_gives_up_the_old_layout() -> None:
    doc = _doc()
    edited = "\n".join(
        f"{line} --- |" if "---" in line else f"{line} 新 |" if line.startswith("|") else line
        for line in docir_to_markdown(doc).split("\n")
    )
    table = markdown_to_docir(edited, doc).blocks[0].table
    assert table is not None and (table.rows, table.cols) == (3, 3)
    assert len(table.cells) == 9


def test_an_imported_markdown_table_reads_pipes_and_breaks() -> None:
    doc = parse_plain_text("", "| 量 | 说明 |\n| --- | --- |\n| $\\|x\\|$ | 上<br>下 |", "doc")
    table = doc.blocks[0].table
    assert table is not None and table.cols == 2
    assert table.cells[2].inlines == [MathInline(latex="|x|")]
    assert table.cells[3].inlines == [*_text("上"), BreakInline(), *_text("下")]


def test_lines_of_an_edited_paragraph_have_their_own_place() -> None:
    lines = markdown_to_docir("第一行  \n第二行", _doc()).blocks[0].lines
    boxes = [line.bbox_mm for line in lines]
    assert len(boxes) == 2 and boxes[0] and boxes[1]
    assert boxes[0][3] <= boxes[1][1], "overlay mode would write them on top of each other"
