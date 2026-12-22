"""Reading name lists: encodings, numbers as shown, empty and repeated cells."""

from __future__ import annotations

from datetime import date, datetime
import io
from typing import Any
import zipfile

from openpyxl import Workbook
import pytest

from inkcraft.docparse.roster import MAX_ROWS, RosterError, read_roster


def _xlsx(rows: list[list[Any]], formats: dict[str, str] | None = None, **sheets: list[list[Any]]) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "名单"
    for row in rows:
        ws.append(row)
    for cell, number_format in (formats or {}).items():
        ws[cell].number_format = number_format
    for name, extra in sheets.items():
        other = wb.create_sheet(name)
        for row in extra:
            other.append(row)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "gb18030", "utf-16"])
def test_csv_encodings_keep_leading_zeros_and_long_numbers(encoding: str) -> None:
    text = "姓名,学号,身份证\r\n李雷,00123,110105199001011234\r\n韩梅梅,0045,=\"000\"\r\n"
    roster = read_roster(text.encode(encoding), "名单.csv")
    assert roster.columns == ["姓名", "学号", "身份证"]
    assert roster.rows == [(2, ["李雷", "00123", "110105199001011234"]), (3, ["韩梅梅", "0045", "000"])]
    assert roster.notices == [] and roster.sheet is None


def test_csv_delimiters_quotes_and_line_breaks() -> None:
    roster = read_roster('姓名;备注\n李雷;"一班;班长\n值日"\n'.encode(), "a.csv")
    assert roster.rows == [(2, ["李雷", "一班;班长\n值日"])]
    assert read_roster("姓名\t学号\n李雷\t007\n".encode(), "a.CSV").rows == [(2, ["李雷", "007"])]


def test_empty_rows_and_cells_and_repeated_headers() -> None:
    text = "\n姓名,电话,,电话,\n李雷,1,x,2,\n,,,,\n韩梅梅,,,3,\n,,,,\n"
    roster = read_roster(text.encode(), "a.csv")
    # The unused last column is dropped; an unnamed one with content is kept.
    assert roster.columns == ["姓名", "电话", "第 3 列", "电话 (2)"]
    # Row numbers stay those of the spreadsheet.
    assert roster.rows == [(3, ["李雷", "1", "x", "2"]), (5, ["韩梅梅", "", "", "3"])]
    assert len(roster.notices) == 3 and "1 个空行" in roster.notices[-1]


def test_excel_values_read_as_shown() -> None:
    data = _xlsx(
        [
            ["学号", "文本学号", "分数", "比例", "金额", "日期", "时间", "整数"],
            [123, "00123", 95.5, 0.85, 1234.5, date(2026, 12, 22), datetime(2026, 12, 22, 9, 5), 3.0],
        ],
        {
            "A2": "00000000", "D2": "0%", "E2": "#,##0.00",
            "F2": 'yyyy"年"m"月"d"日"', "G2": "yyyy/m/d h:mm",
        },
    )
    roster = read_roster(data, "名单.xlsx")
    assert roster.rows[0][1] == [
        "00000123", "00123", "95.5", "85%", "1,234.50", "2026年12月22日", "2026/12/22 09:05", "3",
    ]
    assert roster.notices == []


def test_excel_problems_are_located_by_cell() -> None:
    data = _xlsx([["姓名", "身份证", "合计"], ["李雷", 110105199001011234, "=1+1"], ["韩梅梅", "x", "#N/A"]])
    roster = read_roster(data, "名单.xlsx")
    assert [notice.split("：")[0] for notice in roster.notices] == ["B2", "C2", "C3"]
    assert "15 位" in roster.notices[0] and "公式" in roster.notices[1]
    assert roster.rows[1][1][2] == ""


def test_excel_sheets_can_be_chosen() -> None:
    data = _xlsx([["姓名"], ["李雷"]], None, 二班=[["姓名"], ["韩梅梅"]])
    first, second = read_roster(data, "a.xlsx"), read_roster(data, "a.xlsx", "二班")
    assert (first.sheet, first.sheets) == ("名单", ["名单", "二班"])
    assert second.rows == [(2, ["韩梅梅"])]
    with pytest.raises(RosterError, match="没有名为"):
        read_roster(data, "a.xlsx", "三班")


def test_unusable_files_are_explained() -> None:
    too_many = "姓名\n" + "李雷\n" * (MAX_ROWS + 1)
    huge = io.BytesIO()
    with zipfile.ZipFile(huge, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("xl/worksheets/sheet1.xml", b"\0" * (201 * 1024 * 1024))
    for data, name, message in (
        (b"", "a.csv", "空的"),
        ("姓名,学号\n".encode(), "a.csv", "只有表头"),
        (too_many.encode(), "a.csv", "最多"),
        (b"\xff\xff\xff", "a.csv", "编码"),
        (b"PK not a zip", "a.xlsx", "无法打开"),
        (huge.getvalue(), "a.xlsx", "过大"),
        (b"x", "a.xls", "另存为"),
        (b"x", "a.pdf", "只支持"),
    ):
        with pytest.raises(RosterError, match=message):
            read_roster(data, name)
