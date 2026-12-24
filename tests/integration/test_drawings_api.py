"""Signatures and drawings: keep them, put them on pages, notice when one is gone."""

from __future__ import annotations

from pathlib import Path
import time
from typing import Any, Iterator

from fastapi.testclient import TestClient
import pytest

from inkcraft.api.app import create_app
from inkcraft.config import Settings
from supplement_helpers import make_font

ROOT = Path(__file__).resolve().parents[2]
API = "/api/v1"
SIGNATURE = [[10, 50, 60, 10, 110, 50], [160, 30, 210, 60], [120, 20]]  # 200 wide, 50 high, with a dot
SVG = '<svg xmlns="http://www.w3.org/2000/svg" stroke="black" fill="none"><path d="M0 0H100V50"/></svg>'


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    make_font(tmp_path / "fonts" / "mine.hwfont")
    app = create_app(Settings(
        root_dir=ROOT, fonts_dir=tmp_path / "fonts", data_dir=tmp_path / "data",
        frontend_dist_dir=tmp_path / "none", mock_speed_multiplier=200.0,
    ))  # fmt: skip
    with TestClient(app) as c:
        yield c


def _draw(client: TestClient, name: str = "签名") -> dict[str, Any]:
    r = client.post(f"{API}/drawings", json={"name": name, "strokes": SIGNATURE})
    assert r.status_code == 200, r.text
    return r.json()["drawing"]


def _import(client: TestClient, svg: str, name: str = "logo.svg") -> Any:
    return client.post(f"{API}/drawings/svg", files={"file": (name, svg.encode(), "image/svg+xml")})


def _region(drawing_id: str, **changes: Any) -> dict[str, Any]:
    box = {"x_mm": 100, "y_mm": 200, "width_mm": 40, "height_mm": 20}
    return {"region_id": "sig", "name": "签名", "drawing_id": drawing_id, **box, **changes}


def _compose(client: TestClient, url: str = "layouts", **body: Any) -> dict[str, Any]:
    r = client.post(f"{API}/{url}", json={"writer_id": "w1", **body})
    assert r.status_code == 202, r.text
    deadline = time.monotonic() + 60
    while (task := client.get(f"{API}/tasks/{r.json()['task_id']}").json())["state"] not in ("done", "failed"):
        assert time.monotonic() < deadline, task
        time.sleep(0.02)
    assert task["state"] == "done", task
    return client.get(f"{API}/layouts/{r.json()['layout_id']}").json()


def _error(resp: Any) -> tuple[int, str]:
    return resp.status_code, resp.json()["error"]["code"]


def test_keep_rename_and_delete(client: TestClient) -> None:
    drawing = _draw(client)
    assert (drawing["width"], drawing["height"], len(drawing["strokes"])) == (1000, 250, 3)
    assert _draw(client)["drawing_id"] == drawing["drawing_id"]  # the same lines are the same drawing
    url = f"{API}/drawings/{drawing['drawing_id']}"
    assert client.patch(url, json={"name": " 新名 "}).json()["drawing"]["name"] == "新名"
    assert [d["name"] for d in client.get(f"{API}/drawings").json()["drawings"]] == ["新名"]
    assert client.delete(url).json() == {"deleted": True}
    assert client.get(f"{API}/drawings").json() == {"drawings": []}
    assert _error(client.patch(url, json={"name": "x"})) == (404, "DRAWING_NOT_FOUND")


def test_import_svg(client: TestClient) -> None:
    got = _import(client, SVG).json()
    assert got["drawing"]["name"] == "logo" and got["drawing"]["source"] == "svg"
    assert got["drawing"]["strokes"] == [[0, 0, 1000, 0, 1000, 500]]
    assert _error(_import(client, "x")) == (422, "INVALID_SVG")
    only_text = _import(client, '<svg xmlns="http://www.w3.org/2000/svg"><text>名</text></svg>')
    assert _error(only_text) == (422, "INVALID_SVG") and "转成路径" in only_text.json()["error"]["message"]
    for strokes in ([], [[5, 5]], [[1, 2, 3]]):
        assert _error(client.post(f"{API}/drawings", json={"name": "a", "strokes": strokes})) == (422, "INVALID_DRAWING")


@pytest.mark.parametrize("mode", ["reflow", "overlay", "vertical"])
def test_placed_in_the_region_undistorted(client: TestClient, mode: str) -> None:
    drawing_id = _draw(client)["drawing_id"]
    config: dict[str, Any] = {"regions": [_region(drawing_id, align="center", page_scope="2")]}
    if mode == "vertical":
        config["text"] = {"writing_direction": "vertical"}
    else:
        config["mode"] = mode
    layout = _compose(client, config=config)
    if mode == "overlay":  # has only the pages of the document
        config["regions"][0]["page_scope"] = "1"
        layout = _compose(client, config=config)
    page = layout["pages"][-1]
    assert page["page_index"] == (0 if mode == "overlay" else 1)
    assert page["bbox"] == [100, 205, 140, 215]  # 4:1, as wide as the region, in its middle
    assert page["stats"]["stroke_count"] == 3


def test_alignment_at_the_edges(client: TestClient) -> None:
    drawing_id = _draw(client)["drawing_id"]
    region = _region(drawing_id, height_mm=5, align="right", valign="bottom")
    assert _compose(client, config={"regions": [region]})["pages"][0]["bbox"] == [120, 200, 140, 205]


def test_the_same_signature_on_every_sheet_of_a_name_list(client: TestClient) -> None:
    drawing_id = _draw(client)["drawing_id"]
    name = {"region_id": "who", "name": "姓名", "x_mm": 20, "y_mm": 20}
    body = {
        "config": {"regions": [_region(drawing_id), name]},
        "source_name": "名单.csv",
        "columns": {"who": "姓名"},
        "records": [{"row": i + 2, "label": ch, "texts": {"who": ch}} for i, ch in enumerate("永和")],
    }
    pages = _compose(client, "layouts/batch", **body)["pages"]
    assert [p["bbox"][2:] for p in pages] == [[140, 215], [140, 215]]
    body["columns"] = {"sig": "姓名"}
    body["records"] = [{"row": 2, "label": "永", "texts": {"sig": "永"}}]
    assert _error(client.post(f"{API}/layouts/batch", json=body)) == (422, "REGION_NOT_FOUND")


def test_a_missing_drawing_is_an_error_not_a_blank(client: TestClient) -> None:
    drawing_id = _draw(client)["drawing_id"]
    body = {"config": {"regions": [_region(drawing_id)]}}
    layout_id = _compose(client, **body)["layout_id"]
    ctx = client.app.state.ctx  # type: ignore[attr-defined]
    row = ctx.db._conn.execute("SELECT * FROM layouts WHERE layout_id = ?", (layout_id,)).fetchone()
    source = {**dict(row), "config_json": row["config_json"], "batch_json": None}
    assert ctx._can_make_layout_again(source)
    client.delete(f"{API}/drawings/{drawing_id}")
    assert not ctx._can_make_layout_again(source)  # so the clean-up keeps it
    r = client.post(f"{API}/layouts", json=body)
    assert _error(r) == (422, "DRAWING_NOT_FOUND") and "签名" in r.json()["error"]["message"]
    body["config"]["regions"][0]["enabled"] = False
    assert client.post(f"{API}/layouts", json=body).status_code == 202
