"""Read a name list (.xlsx or .csv) as text exactly as the spreadsheet shows it."""

from __future__ import annotations

import csv
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
import io
import re
from typing import Any
import zipfile

MAX_ROWS = 500
MAX_COLUMNS = 60
MAX_CELL_CHARS = 2000
# An .xlsx is a zip; a small file must not unpack into gigabytes.
_MAX_UNPACKED_BYTES = 200 * 1024 * 1024
# Excel keeps 15 significant digits; the rest of a longer number is already lost in the file.
_EXCEL_DIGITS = 15


class RosterError(ValueError):
    """The file cannot be used; the message is shown to the user."""


@dataclass
class Roster:
    columns: list[str]
    # (row number as shown in the spreadsheet, one text per column)
    rows: list[tuple[int, list[str]]]
    sheet: str | None = None
    sheets: list[str] = field(default_factory=list)
    notices: list[str] = field(default_factory=list)


def read_roster(data: bytes, filename: str, sheet: str | None = None) -> Roster:
    ext = filename.lower().rsplit(".", 1)[-1]
    if ext == "xlsx":
        return _read_xlsx(data, sheet)
    if ext == "csv":
        return _tabulate(_read_csv(data))
    if ext == "xls":
        raise RosterError("不支持旧的 .xls 格式，请在 Excel 或 WPS 中另存为 .xlsx 后再导入")
    raise RosterError("只支持 .xlsx 和 .csv 名单")


# ---------------------------------------------------------------------------
# CSV
# ---------------------------------------------------------------------------

def _decode(data: bytes) -> str:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        encodings = ["utf-16"]
    else:
        encodings = ["utf-8-sig", "gb18030"]
    for encoding in encodings:
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise RosterError("无法识别 CSV 的文字编码，请另存为 UTF-8 编码的 CSV，或改用 .xlsx")


def _read_csv(data: bytes) -> list[list[str]]:
    text = _decode(data)
    if "\0" in text:
        raise RosterError("这不是有效的 CSV 文件")
    first_line = next((line for line in text.splitlines() if line.strip()), "")
    outside_quotes = re.sub(r'"[^"]*"', "", first_line)
    delimiter = max(",\t;", key=outside_quotes.count)
    try:
        rows = list(csv.reader(io.StringIO(text, newline=""), delimiter=delimiter))
    except csv.Error as exc:
        raise RosterError(f"CSV 格式有误：{exc}") from exc
    return [[_unwrap_formula_text(cell) for cell in row] for row in rows]


def _unwrap_formula_text(cell: str) -> str:
    """``="00123"`` is how some programs keep leading zeros in a CSV."""
    match = re.fullmatch(r'\s*="(.*)"\s*', cell, re.DOTALL)
    return match.group(1) if match else cell


# ---------------------------------------------------------------------------
# Excel
# ---------------------------------------------------------------------------

def _read_xlsx(data: bytes, sheet: str | None) -> Roster:
    from openpyxl import load_workbook

    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            if sum(info.file_size for info in zf.infolist()) > _MAX_UNPACKED_BYTES:
                raise RosterError("Excel 文件展开后过大，请只保留名单所在的工作表")
        values = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        formulas = load_workbook(io.BytesIO(data), read_only=True, data_only=False)
    except RosterError:
        raise
    except Exception as exc:  # openpyxl raises many types for damaged or encrypted files
        raise RosterError("无法打开这个 Excel 文件，它可能已损坏或设有密码") from exc

    try:
        sheets = [ws.title for ws in values.worksheets if ws.sheet_state == "visible"]
        if not sheets:
            raise RosterError("Excel 文件中没有可见的工作表")
        if sheet is not None and sheet not in sheets:
            raise RosterError(f"没有名为「{sheet}」的工作表")
        name = sheet or sheets[0]

        problems: list[str] = []
        raw: list[list[str]] = []
        value_rows = values[name].iter_rows(max_col=MAX_COLUMNS + 1)
        formula_rows = formulas[name].iter_rows(max_col=MAX_COLUMNS + 1)
        for row_no, (cells, sources) in enumerate(zip(value_rows, formula_rows), start=1):
            if row_no > MAX_ROWS * 4:
                raise RosterError(f"工作表超过 {MAX_ROWS * 4} 行，请删去名单以外的内容")
            texts: list[str] = []
            for cell, source in zip(cells, sources):
                text, problem = _cell_text(cell.value, cell.number_format or "General")
                if cell.value is None and source.value is not None:
                    problem = "公式没有保存计算结果，请在 Excel 中打开并保存一次"
                if problem:
                    problems.append(f"{source.coordinate}：{problem}")
                texts.append(text)
            raw.append(texts)
    except RosterError:
        raise
    except Exception as exc:
        raise RosterError("读取工作表时出错，文件可能已损坏") from exc
    finally:
        values.close()
        formulas.close()

    roster = _tabulate(raw)
    roster.sheet, roster.sheets = name, sheets
    shown = problems[:20]
    if len(problems) > len(shown):
        shown.append(f"另有 {len(problems) - len(shown)} 个单元格有同类问题")
    roster.notices.extend(shown)
    return roster


def _cell_text(value: Any, number_format: str) -> tuple[str, str | None]:
    """The text a spreadsheet shows for a cell, and what is wrong with it, if anything."""
    if value is None:
        return "", None
    if isinstance(value, bool):
        return ("TRUE" if value else "FALSE"), None
    if isinstance(value, str):
        if re.fullmatch(r"#(N/A|REF!|VALUE!|DIV/0!|NAME\?|NUM!|NULL!)", value):
            return "", f"单元格显示错误值 {value}，已按空白处理"
        return value, None
    if isinstance(value, (datetime, date, time, timedelta)):
        return _date_text(value, number_format), None
    if isinstance(value, (int, float)):
        return _number_text(value, number_format)
    return str(value), None


def _number_text(value: int | float, number_format: str) -> tuple[str, str | None]:
    code = re.sub(r"\[[^\]]*\]|\"|\\", "", number_format.split(";", 1)[0]).strip()
    if abs(value) >= 10**_EXCEL_DIGITS:
        return f"{value:.0f}", "数字超过 15 位，Excel 已丢失末尾几位；请把这一列设为文本后重新输入"
    if re.fullmatch(r"0+", code):  # e.g. 00000000 for student numbers
        return f"{'-' if value < 0 else ''}{abs(value):0{len(code)}.0f}", None
    match = re.fullmatch(r"(#,##)?0(?:\.(0+))?(%?)", code)
    if match:
        grouping, decimals, percent = match.groups()
        shown = value * 100 if percent else value
        return f"{shown:{',' if grouping else ''}.{len(decimals or '')}f}{percent}", None
    if isinstance(value, float) and not value.is_integer():
        return f"{value:.{_EXCEL_DIGITS}g}", None
    return f"{value:.0f}", None


def _date_text(value: datetime | date | time | timedelta, number_format: str) -> str:
    if isinstance(value, timedelta):
        minutes = int(value.total_seconds() // 60)
        return f"{minutes // 60}:{minutes % 60:02d}"
    if isinstance(value, time):
        return value.strftime("%H:%M")
    if "年" in number_format:
        text = f"{value.year}年{value.month}月" + (f"{value.day}日" if "日" in number_format else "")
    elif "/" in number_format:
        text = f"{value.year}/{value.month}/{value.day}"
    else:
        text = f"{value.year}-{value.month:02d}-{value.day:02d}"
    if isinstance(value, datetime) and "h" in number_format.lower():
        text += value.strftime(" %H:%M")
    return text


# ---------------------------------------------------------------------------
# Header, empty rows, and column names
# ---------------------------------------------------------------------------

def _tabulate(raw: list[list[str]]) -> Roster:
    """The first row with content is the header; rows without any content are left out."""
    numbered = [(no, [cell.strip() for cell in row]) for no, row in enumerate(raw, start=1)]
    filled = [(no, row) for no, row in numbered if any(row)]
    if not filled:
        raise RosterError("名单是空的")
    header, body = filled[0][1], filled[1:]
    if not body:
        raise RosterError("名单只有表头，没有内容。第一行应为列名，如「姓名」「学号」")
    if len(body) > MAX_ROWS:
        raise RosterError(f"名单有 {len(body)} 行，一次最多 {MAX_ROWS} 行，请分成几个文件")

    width = max(len(row) for _, row in filled)
    used = [i for i in range(width) if any(i < len(row) and row[i] for _, row in filled)]
    if len(used) > MAX_COLUMNS:
        raise RosterError(f"名单超过 {MAX_COLUMNS} 列，请删去不需要的列")

    notices: list[str] = []
    columns: list[str] = []
    for i in used:
        name = header[i] if i < len(header) else ""
        if not name:
            name = f"第 {i + 1} 列"
            notices.append(f"第 {i + 1} 列没有列名，暂称「{name}」")
        if name in columns:
            n = 2
            while f"{name} ({n})" in columns or f"{name} ({n})" in header:
                n += 1
            notices.append(f"有多列都叫「{name}」，第 {i + 1} 列改称「{name} ({n})」")
            name = f"{name} ({n})"
        columns.append(name)

    first, last = body[0][0], body[-1][0]
    skipped = (last - first + 1) - len(body)
    if skipped:
        notices.append(f"已跳过 {skipped} 个空行")
    rows = [(no, [row[i] if i < len(row) else "" for i in used]) for no, row in body]
    for no, row in rows:
        for column, cell in zip(columns, row):
            if len(cell) > MAX_CELL_CHARS:
                raise RosterError(f"第 {no} 行「{column}」超过 {MAX_CELL_CHARS} 个字")
    return Roster(columns=columns, rows=rows, notices=notices)
