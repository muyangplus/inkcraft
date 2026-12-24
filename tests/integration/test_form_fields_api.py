"""From an empty form to handwriting in its blanks."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
import time
from typing import Any

from fastapi.testclient import TestClient
import pymupdf
import pytest

from inkcraft.api.app import create_app
from inkcraft.config import Settings

ROOT = Path(__file__).resolve().parents[2]
API = "/api/v1"
MM = 72 / 25.4


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    settings = Settings(
        root_dir=ROOT, fonts_dir=ROOT / "fonts", data_dir=tmp_path / "data", frontend_dist_dir=tmp_path / "no_dist"
    )
    with TestClient(create_app(settings)) as c:
        yield c


def _form_pdf() -> bytes:
    """Ten boxes of 7 mm, below them three lines 10 mm apart."""
    pdf = pymupdf.open()
    page = pdf.new_page(width=210 * MM, height=297 * MM)
    page.insert_text((30 * MM, 47 * MM), "学号", fontname="china-s", fontsize=12)
    lines = [(30, 50, 100, 50), (30, 57, 100, 57)]
    lines += [(30 + 7 * i, 50, 30 + 7 * i, 57) for i in range(11)]
    lines += [(30, 100 + 10 * i, 150, 100 + 10 * i) for i in range(3)]
    for x0, y0, x1, y1 in lines:
        page.draw_line((x0 * MM, y0 * MM), (x1 * MM, y1 * MM), width=0.7)
    return pdf.tobytes()


def _upload(client: TestClient) -> dict[str, Any]:
    response = client.post(f"{API}/backgrounds", files={"file": ("form.pdf", _form_pdf())})
    assert response.status_code == 201
    return response.json()["background"]


def _detect(client: TestClient, background_id: str, **page: Any) -> list[dict[str, Any]]:
    response = client.post(f"{API}/form-fields", json={"background_id": background_id, "page": page})
    assert response.status_code == 200, response.text
    return response.json()["fields"]


def _strokes(client: TestClient, regions: list[dict[str, Any]]) -> list[tuple[float, float, float, float]]:
    """Boxes of the strokes composed for the regions."""
    writer = client.get(f"{API}/writers").json()["writers"][0]["writer_id"]
    body = {"doc_id": None, "writer_id": writer, "config": {"regions": regions}}
    layout_id = client.post(f"{API}/layouts", json=body).json()["layout_id"]
    deadline = time.monotonic() + 30
    while client.get(f"{API}/layouts/{layout_id}").status_code != 200:
        assert time.monotonic() < deadline
        time.sleep(0.05)
    page = client.app.state.ctx.load_composed_page(layout_id, 0)  # type: ignore[attr-defined]
    return [(min(s.pts[::2]), min(s.pts[1::2]), max(s.pts[::2]), max(s.pts[1::2])) for s in page.strokes]


def test_text_lands_in_the_boxes_and_on_the_lines(client: TestClient) -> None:
    boxes, lines = _detect(client, _upload(client)["background_id"])
    assert (boxes["kind"], boxes["name"], boxes["region"]["box_columns"]) == ("grid", "学号", 10)
    assert (lines["kind"], lines["region"]["lines_per_page"]) == ("lines", 3)

    drawn = _strokes(client, [{"region_id": "a", "text": "2024013579", **boxes["region"]}])
    used = set()
    for x0, y0, x1, y1 in drawn:
        column = int((x0 - 30) // 7)
        used.add(column)
        assert 30 + 7 * column <= x0 and x1 <= 37 + 7 * column, "a digit crosses its box"
        assert 50 <= y0 and y1 <= 57
    assert used == set(range(10))

    drawn = _strokes(client, [{"region_id": "b", "text": "实验\n数实\n验实", **lines["region"]}])
    for row in range(3):
        bottom = max(y1 for _, y0, _, y1 in drawn if 90 + 10 * row <= (y0 + y1) / 2 < 100 + 10 * row)
        assert 96.5 + 10 * row <= bottom <= 100 + 10 * row


def test_blanks_follow_the_placement_of_the_form(client: TestClient) -> None:
    background = _upload(client)["background_id"]
    plain = _detect(client, background)[0]["region"]
    moved = _detect(client, background, underlay_offset_x_mm=5, underlay_offset_y_mm=-3)[0]["region"]
    assert moved["x_mm"] - plain["x_mm"] == pytest.approx(5, abs=0.05)
    assert moved["y_mm"] - plain["y_mm"] == pytest.approx(-3, abs=0.05)
    # Shifted far down, the ruled lines are off the sheet
    assert [f["kind"] for f in _detect(client, background, underlay_offset_y_mm=200)] == ["grid"]


def test_equal_characters_in_boxes_differ_and_excess_is_cut(client: TestClient) -> None:
    region = {"region_id": "a", "x_mm": 20, "y_mm": 20, "width_mm": 40, "height_mm": 20, "box_columns": 4, "box_rows": 2}
    drawn = _strokes(client, [{**region, "text": "1111\n1111111"}])
    shapes = {(round((x0 - 20) % 10, 2), round((y0 - 20) % 10, 2)) for x0, y0, _, _ in drawn}
    assert len(shapes) > 1
    assert max(x1 for *_, x1, _ in drawn) <= 60 and max(y1 for *_, y1 in drawn) <= 40


def test_missing_form_is_explained_and_text_is_deleted_with_it(client: TestClient) -> None:
    background = _upload(client)["background_id"]
    folder = client.app.state.ctx.settings.DATA_DIR / "backgrounds"  # type: ignore[attr-defined]
    assert (folder / f"{background}.chars.json").is_file()
    assert client.delete(f"{API}/backgrounds/{background}").status_code == 200
    assert not list(folder.glob(f"{background}*"))
    assert client.post(f"{API}/form-fields", json={"background_id": background}).status_code == 404
    assert client.post(f"{API}/form-fields", json={}).status_code == 400
