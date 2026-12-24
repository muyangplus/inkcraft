"""Blanks of an empty form, found on forms drawn here (no real scans are available)."""

from __future__ import annotations

import io

import numpy as np
from PIL import Image, ImageFilter
import pymupdf
import pytest

from inkcraft.docparse.form_fields import FormField, detect_form_fields, pdf_page_chars

MM = 72 / 25.4
W, H = 210.0, 297.0


class _Form:
    """A PDF page drawn in mm."""

    def __init__(self) -> None:
        self.pdf = pymupdf.open()
        self.page = self.pdf.new_page(width=W * MM, height=H * MM)

    def line(self, x0: float, y0: float, x1: float, y1: float, dashes: str | None = None, color=(0, 0, 0)) -> None:
        self.page.draw_line((x0 * MM, y0 * MM), (x1 * MM, y1 * MM), width=0.7, dashes=dashes, color=color)

    def grid(self, xs: list[float], ys: list[float], sides: bool = True, color=(0, 0, 0)) -> None:
        for y in ys:
            self.line(xs[0], y, xs[-1], y, color=color)
        for x in xs if sides else xs[1:-1]:
            self.line(x, ys[0], x, ys[-1], color=color)

    def text(self, x: float, y: float, text: str, size: float = 12) -> None:
        self.page.insert_text((x * MM, y * MM), text, fontname="china-s", fontsize=size)

    def image(self) -> Image.Image:
        pix = self.page.get_pixmap(dpi=150)
        return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)

    def fields(self, image: Image.Image | None = None, with_text: bool = True) -> list[FormField]:
        chars = pdf_page_chars(self.page) if with_text else []
        return detect_form_fields(image or self.image(), W, H, chars).fields


def _scanned(image: Image.Image, degrees: float) -> Image.Image:
    """As from a flatbed: a little askew, uneven light, noise, blur and JPEG artefacts."""
    tilted = image.rotate(degrees, Image.Resampling.BICUBIC, fillcolor="white").filter(ImageFilter.GaussianBlur(0.7))
    a = np.asarray(tilted).astype(np.float32)
    a *= np.linspace(0.75, 1.0, a.shape[1], dtype=np.float32)[None, :, None]
    a += np.random.default_rng(1).normal(0, 5, a.shape[:2])[..., None]
    out = io.BytesIO()
    Image.fromarray(a.clip(0, 255).astype(np.uint8)).save(out, "JPEG", quality=70)
    return Image.open(out)


def _registration() -> _Form:
    form = _Form()
    form.text(90, 24, "登记表", 16)
    form.grid([20, 45, 100, 125, 190], [30, 40, 50])
    for x, y, label in ((27, 36.5, "姓名"), (107, 36.5, "性别"), (27, 46.5, "学号"), (107, 46.5, "电话")):
        form.text(x, y, label)
    form.grid([20, 190], [50, 90])
    form.text(22, 56, "备注：")
    return form


def test_empty_cells_are_named_after_the_label_beside_them() -> None:
    fields = _registration().fields()
    assert [f.name for f in fields] == ["姓名", "性别", "学号", "电话", "备注"]
    name, note = fields[0], fields[-1]
    assert (name.x_mm, name.y_mm) == pytest.approx((45.7, 30.7), abs=0.3)
    assert (name.width_mm, name.height_mm) == pytest.approx((53.6, 8.6), abs=0.4)
    # The large cell is written in below its label
    assert note.y_mm > 56 and note.y_mm + note.height_mm == pytest.approx(89.3, abs=0.4)


@pytest.mark.parametrize("degrees", [0.0, 1.3, -2.0])
def test_scan_gives_the_same_cells(degrees: float) -> None:
    form = _registration()
    clean = form.fields(with_text=False)
    scan = detect_form_fields(_scanned(form.image(), degrees), W, H)
    assert scan.skew_deg == pytest.approx(-degrees, abs=0.2)
    assert len(scan.fields) == len(clean)
    for a, b in zip(clean, scan.fields):
        assert (a.width_mm, a.height_mm) == pytest.approx((b.width_mm, b.height_mm), abs=1.0)


def test_columns_name_the_rows_below_and_two_way_tables_use_both() -> None:
    form = _Form()
    form.grid([20, 80, 140, 190], [30, 40, 50, 60], sides=False)  # open on the left and right
    for x, label in ((24, "日期"), (84, "品名"), (144, "数量")):
        form.text(x, 36.5, label)
    form.grid([20, 80, 140, 190], [100, 110, 120], color=(0.75, 0.8, 0.9))
    for x, y, label in ((45, 106.5, "项目"), (108, 106.5, "优"), (163, 106.5, "良"), (45, 116.5, "出勤")):
        form.text(x, y, label)
    assert [f.name for f in form.fields()] == ["日期", "品名", "数量", "日期 2", "品名 2", "数量 2", "出勤·优", "出勤·良"]


def test_underlines_solid_dashed_and_dotted() -> None:
    form = _Form()
    form.text(20, 60, "姓名：")
    form.line(34, 60.8, 80, 60.8)
    form.text(90, 60, "班级：")
    form.line(104, 60.8, 150, 60.8, dashes="[2 2] 0")
    form.text(20, 80, "签名")
    for i in range(25):  # one dot for each half-width character, as SimSun prints them
        form.line(30 + 2.1 * i, 79.8, 30.4 + 2.1 * i, 79.8)
    fields = form.fields()
    assert [(f.kind, f.name) for f in fields] == [("line", "姓名"), ("line", "班级"), ("line", "签名")]
    first = fields[0]
    assert first.x_mm == pytest.approx(34.2, abs=0.5) and first.width_mm == pytest.approx(45.6, abs=0.8)
    assert first.y_mm + first.height_mm == pytest.approx(60.3, abs=0.4)


def test_evenly_spaced_lines_are_one_area_unless_each_has_a_label() -> None:
    form = _Form()
    form.text(20, 48, "实验目的（必填）：")
    for i in range(5):
        form.line(20, 60 + 10 * i, 190, 60 + 10 * i)
    for i, label in enumerate(("姓名", "班级", "学号")):
        form.text(20, 140 + 10 * i, label)
        form.line(32, 141 + 10 * i, 100, 141 + 10 * i)
    fields = form.fields()
    assert [(f.kind, f.rows, f.name) for f in fields] == [
        ("lines", 5, "实验目的（必填）"), ("line", 1, "姓名"), ("line", 1, "班级"), ("line", 1, "学号")
    ]
    assert fields[0].pitch_mm == pytest.approx(10, abs=0.1)


def test_rows_of_small_boxes_are_one_field() -> None:
    form = _Form()
    form.text(20, 38, "身份证号")
    form.grid([20 + 5.5 * i for i in range(19)], [40, 47])
    form.grid([20 + 9 * i for i in range(16)], [100 + 9 * i for i in range(5)])
    number, essay = form.fields()
    assert (number.kind, number.rows, number.columns, number.name) == ("grid", 1, 18, "身份证号")
    assert (essay.rows, essay.columns) == (4, 15)


def test_print_is_not_mistaken_for_blanks() -> None:
    form = _Form()
    for i in range(30):
        form.text(20, 40 + 6 * i, "一二三王工正面下面这段是印刷的文字不应当被识别为空位"[i % 5 :] + "十日目田")
    form.text(20, 250, "这一行印刷文字带下划线")
    form.line(20, 250.8, 66, 250.8)
    form.line(20, 15, 190, 15)  # rule below a page header
    assert form.fields() == []
    assert detect_form_fields(Image.new("RGB", (1240, 1754), "white"), W, H).fields == []
