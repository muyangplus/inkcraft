"""Recognized lines of a photo become paragraphs; with the `ocr` extra also real recognition."""

from __future__ import annotations

from collections.abc import Iterator
import io
from pathlib import Path

from fastapi.testclient import TestClient
import numpy as np
from PIL import Image
import pytest

from inkcraft.api.app import create_app
from inkcraft.config import Settings
from inkcraft.docparse import photo_text
from inkcraft.docparse.photo_text import PhotoTextUnavailable, is_photo_text_available, recognize_photo

LINE = 40  # height of a line of text


def _quad(x: float, y: float, chars: float, height: float = LINE, tilt: float = 0.0) -> list[list[float]]:
    corners = np.array([[x, y], [x + chars * height, y], [x + chars * height, y + height], [x, y + height]])
    cos, sin = np.cos(tilt), np.sin(tilt)
    return (corners @ np.array([[cos, sin], [-sin, cos]]) + [200, 0]).tolist()


def _png(size: tuple[int, int] = (1400, 1000), color: str = "white") -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, color).save(out, "PNG")
    return out.getvalue()


@pytest.fixture
def recognized(monkeypatch: pytest.MonkeyPatch):
    def run(items: list[tuple[list[list[float]], str]], score: float = 0.9) -> photo_text.PhotoText:
        found = [[quad, text, score] for quad, text in items]
        monkeypatch.setattr(photo_text, "_load_engine", lambda: lambda _image: (found or None, None))
        return recognize_photo(_png())

    return run


def test_lines_of_a_paragraph_are_joined(recognized) -> None:
    result = recognized(
        [
            (_quad(80, 0, 18), "春天来了，校园里的花开了，同学们在树下"),
            (_quad(0, 64, 20), "读书、写字。老师说，要珍惜这样的好时"),
            (_quad(0, 128, 1), "光。"),
            (_quad(80, 192, 18), "下午我们去操场集合。"),
        ]
    )
    assert result.text == (
        "春天来了，校园里的花开了，同学们在树下读书、写字。老师说，要珍惜这样的好时光。\n\n下午我们去操场集合。"
    )


def test_english_lines_are_joined_with_spaces(recognized) -> None:
    result = recognized(
        [
            (_quad(0, 0, 20), "The quick brown fox jumps over the lazy dog, which was"),
            (_quad(0, 64, 16), "sleeping, and then runs away with aston-"),
            (_quad(0, 128, 8), "ishing speed."),
        ]
    )
    assert result.text == (
        "The quick brown fox jumps over the lazy dog, which was sleeping, "
        "and then runs away with astonishing speed."
    )


def test_headings_lists_and_gaps_start_new_paragraphs(recognized) -> None:
    result = recognized(
        [
            (_quad(200, 0, 5, height=64), "运动会"),
            (_quad(0, 90, 20), "一、早上七点半在校门口集合，不要迟到了"),
            (_quad(0, 154, 20), "2.带水杯和毛巾，还有自己的号码牌和鞋"),
            (_quad(0, 218, 20), "3.5米以外的同学请站到跑道外面去等候"),
            (_quad(0, 400, 20), "以上事项请各位同学互相转告，谢谢大家"),
        ]
    )
    assert result.text.split("\n\n") == [
        "运动会",
        "一、早上七点半在校门口集合，不要迟到了",
        "2.带水杯和毛巾，还有自己的号码牌和鞋3.5米以外的同学请站到跑道外面去等候",
        "以上事项请各位同学互相转告，谢谢大家",
    ]


def test_a_tilted_photo_keeps_its_rows(recognized) -> None:
    items = []
    for row in range(3):  # each row in two boxes; tilted, the right one is as low as the next row
        items += [
            (_quad(0, row * 64, 12, tilt=0.1), f"左{row}"),
            (_quad(500, row * 64, 12, tilt=0.1), f"右{row}"),
        ]
    result = recognized(items[::-1])
    assert result.text == "左0右0左1右1左2右2"
    assert result.sideways is False


def test_words_far_apart_stay_apart(recognized) -> None:
    assert recognized([(_quad(0, 0, 3), "姓名："), (_quad(400, 4, 3), "班级：")]).text == "姓名： 班级："


def test_a_sideways_photo_is_noticed(recognized) -> None:
    result = recognized([(_quad(i * 64, 0, 0.1, height=400), f"第{i}行") for i in range(4)])
    assert result.sideways is True


def test_nothing_found(recognized) -> None:
    result = recognized([])
    assert (result.text, result.lines, result.sideways) == ("", [], False)


# Requests --------------------------------------------------------------


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    with TestClient(create_app(Settings(data_dir=tmp_path / "data", fonts_dir=tmp_path / "fonts"))) as c:
        yield c


def _post(client: TestClient, data: bytes):
    return client.post("/api/v1/photo-text", files={"file": ("a.jpg", data)})


def test_request_returns_positions_as_fractions(client: TestClient, recognized) -> None:
    recognized([(_quad(0, 100, 10), "你好")])
    body = _post(client, _png()).json()
    assert body["text"] == "你好"
    assert body["lines"][0]["box"] == pytest.approx([200 / 1400, 0.1, 600 / 1400, 0.14], abs=1e-3)


def test_unreadable_photos_are_refused(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    assert _post(client, b"").status_code == 400
    assert _post(client, b"not a picture").json()["error"]["code"] == "INVALID_PHOTO"
    assert _post(client, _png()[:200]).json()["error"]["code"] == "INVALID_PHOTO"
    monkeypatch.setattr(photo_text, "MAX_PIXELS", 1000)
    assert "过大" in _post(client, _png()).json()["error"]["message"]


def test_missing_component_is_explained(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail() -> None:
        raise PhotoTextUnavailable("no module")

    monkeypatch.setattr(photo_text, "_load_engine", fail)
    response = _post(client, _png())
    assert (response.status_code, response.json()["error"]["code"]) == (503, "OCR_UNAVAILABLE")
    monkeypatch.setattr(photo_text.importlib.util, "find_spec", lambda _name: None)
    assert client.get("/api/v1/photo-text").json() == {"available": False}


@pytest.mark.skipif(not is_photo_text_available(), reason="ocr extra not installed")
def test_real_recognition_follows_the_orientation_tag() -> None:
    from PIL import ImageDraw, ImageFont

    image = Image.new("RGB", (900, 260), (235, 232, 224))
    font = ImageFont.load_default(size=48)
    ImageDraw.Draw(image).text((60, 90), "Inkcraft 2026", font=font, fill=(40, 40, 50))
    exif = Image.Exif()
    exif[0x112] = 6  # to be shown turned clockwise
    out = io.BytesIO()
    image.rotate(90, expand=True).save(out, "JPEG", exif=exif)
    result = recognize_photo(out.getvalue())
    assert (result.width, result.height) == (900, 260)
    assert result.text.replace(" ", "") == "Inkcraft2026"
