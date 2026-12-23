"""Filling a form in from a name list, writing it sheet by sheet, and going on after a stop (MockGrbl)."""

from __future__ import annotations

from pathlib import Path
import time
from typing import Any, Iterator

from fastapi.testclient import TestClient
import pytest

from inkcraft.api.app import create_app
from inkcraft.config import Settings

ROOT = Path(__file__).resolve().parents[2]
API = "/api/v1"
LIN = "11111111-1111-4111-8111-111111111101"
NAMES = ["永和", "九年", "", "和九"]


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    settings = Settings(
        root_dir=ROOT,
        fonts_dir=ROOT / "fonts",
        data_dir=tmp_path / "data",
        frontend_dist_dir=tmp_path / "no_dist",
        mock_speed_multiplier=500.0,
    )
    with TestClient(create_app(settings)) as c:
        yield c


def _wait(cond: Any, timeout_s: float = 40.0) -> Any:
    deadline = time.monotonic() + timeout_s
    while not (value := cond()):
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.01)
    return value


def _region(region_id: str, y: float, **extra: Any) -> dict[str, Any]:
    return {
        "region_id": region_id, "role": "field", "page_scope": "1",
        "x_mm": 30, "y_mm": y, "width_mm": 40, "height_mm": 10, **extra,
    }


def _records(names: list[str]) -> list[dict[str, Any]]:
    return [{"row": i + 2, "label": name or "（空）", "texts": {"name": name}} for i, name in enumerate(names)]


def _submit(client: TestClient, records: list[dict[str, Any]], **body: Any) -> dict[str, Any]:
    payload = {
        "writer_id": LIN,
        "config": {"regions": [_region("name", 30)]},
        "source_name": "一班.xlsx",
        "columns": {"name": "姓名"},
        "records": records,
        **body,
    }
    r = client.post(f"{API}/layouts/batch", json=payload)
    assert r.status_code == 202, r.text
    return r.json()


def _layout(client: TestClient, records: list[dict[str, Any]], **body: Any) -> dict[str, Any]:
    created = _submit(client, records, **body)
    _wait(lambda: client.get(f"{API}/tasks/{created['task_id']}").json()["state"] == "done")
    return client.get(f"{API}/layouts/{created['layout_id']}").json()


def test_uploaded_list_is_read_without_being_stored(client: TestClient) -> None:
    before = client.get(f"{API}/documents").json()
    file = {"file": ("一班.csv", "姓名,学号\n永和,007\n".encode("gb18030"), "text/csv")}
    roster = client.post(f"{API}/roster", files=file).json()
    assert roster["columns"] == ["姓名", "学号"] and roster["rows"] == [{"row": 2, "cells": ["永和", "007"]}]
    assert client.get(f"{API}/documents").json() == before
    bad = client.post(f"{API}/roster", files={"file": ("a.xls", b"x", "application/octet-stream")})
    assert (bad.status_code, bad.json()["error"]["code"]) == (422, "INVALID_ROSTER")


def test_each_row_gets_its_own_sheet_and_blank_ones_are_left_out(client: TestClient) -> None:
    layout = _layout(client, _records(NAMES))
    batch = layout["batch"]
    assert layout["page_count"] == 3 and batch["template_pages"] == [0, 0, 0]
    assert [(r["first_page"], r["page_count"]) for r in batch["records"]] == [(0, 1), (1, 1), (None, 0), (2, 1)]
    assert [i["kind"] for i in batch["records"][2]["issues"]] == ["empty"]
    assert [p["page_index"] for p in layout["pages"]] == [0, 1, 2]
    assert all(box["page_index"] == p["page_index"] for p in layout["pages"] for box in p["missing_glyphs"])
    # The same input is not composed twice; an ordinary layout says it has no list.
    assert _submit(client, _records(NAMES))["layout_id"] == layout["layout_id"]
    assert _layout(client, _records(NAMES[:1]))["layout_id"] != layout["layout_id"]


def test_document_text_is_repeated_on_every_sheet(client: TestClient) -> None:
    doc = client.post(f"{API}/documents/text", json={"title": "奖状", "text": "永和九年"}).json()
    config = {"regions": [_region("name", 200), _region("back", 30, page_scope="2")]}
    records = [
        {"row": 2, "label": "永", "texts": {"name": "永", "back": "九"}},
        {"row": 3, "label": "和", "texts": {"name": "和", "back": ""}},
    ]
    layout = _layout(
        client, records, doc_id=doc["doc_id"], config=config, columns={"name": "姓名", "back": "备注"}
    )
    # The second row has nothing for the back, so that sheet side is not asked for.
    assert layout["batch"]["template_pages"] == [0, 1, 0]
    assert layout["pages"][0]["stats"]["stroke_count"] > layout["pages"][1]["stats"]["stroke_count"]
    assert layout["pages"][2]["placed_blocks"]


@pytest.mark.parametrize(
    "layout_mode", [{}, {"text": {"writing_direction": "vertical"}}, {"mode": "overlay"}], ids=["reflow", "vertical", "overlay"]
)
def test_problems_are_listed_by_row_and_column(client: TestClient, layout_mode: dict[str, Any]) -> None:
    config = {
        **layout_mode,
        "regions": [
            _region("name", 30, auto_fit=False, font_size_mm=8),
            _region("note", 60, font_size_mm=8),
            _region("text", 90, single_line=False, font_size_mm=8, auto_fit=False),
        ]
    }
    fine = {"name": "永和", "note": "永和", "text": "永和"}
    records = [
        {"row": 2, "label": "a", "texts": fine},
        {"row": 4, "label": "b", "texts": {"name": "永和九年" * 3, "note": "永和九年" * 3, "text": "永和九年" * 9}},
        {"row": 5, "label": "c", "texts": {**fine, "name": "永\U0002000b"}},
    ]
    columns = {"name": "姓名", "note": "备注", "text": "评语"}
    good, bad, missing = _layout(client, records, config=config, columns=columns)["batch"]["records"]
    assert good["issues"] == []
    assert [(i["column"], i["kind"]) for i in bad["issues"]] == [
        ("姓名", "overflow"), ("备注", "shrunk"), ("评语", "overflow"),
    ]
    assert [(i["column"], i["kind"]) for i in missing["issues"]] == [("姓名", "missing_glyph")]
    assert "\U0002000b" in missing["issues"][0]["message"]


def test_columns_must_match_enabled_regions(client: TestClient) -> None:
    body = {
        "config": {"regions": [_region("name", 30, enabled=False)]},
        "source_name": "a.csv", "columns": {"name": "姓名"}, "records": _records(["永"]),
    }
    r = client.post(f"{API}/layouts/batch", json=body)
    assert (r.status_code, r.json()["error"]["code"]) == (422, "REGION_NOT_FOUND")


def test_writing_stops_between_sheets_and_goes_on_at_the_right_record(client: TestClient) -> None:
    layout_id = _layout(client, _records(NAMES))["layout_id"]
    client.post(f"{API}/machine/connect", json={"port": "MOCK", "profile_id": "corexy_servo_a4", "mock": True})
    job_id = client.post(f"{API}/jobs", json={"layout_id": layout_id}).json()["job_id"]

    def state(job: str) -> str:
        return client.get(f"{API}/jobs/{job}").json()["job_state"]

    _wait(lambda: state(job_id) == "WAIT_PAPER")
    client.post(f"{API}/jobs/{job_id}/paper-ready", json={"page_index": 1})
    _wait(lambda: client.get(f"{API}/jobs/current").json()["active"]["next_page_index"] == 2)
    client.post(f"{API}/machine/estop")

    point = client.get(f"{API}/jobs/current").json()["recoverable"]
    # Two sheets are done and the empty third row has none, so the fourth is next.
    assert point["page_index"] == 2 and point["record_title"].startswith("第 4 / 4 份「和九」")
    assert "第 5 行" in point["record_title"] and point["document_name"] == "一班.xlsx"
    [item] = client.get(f"{API}/jobs").json()["jobs"]
    progress = item["batch"]
    assert (progress["record_count"], progress["records_done"]) == (3, 2)
    assert progress["next_record"] == point["record_title"] and item["document_name"] == "一班.xlsx"

    client.post(f"{API}/machine/unlock")
    again = client.post(f"{API}/jobs/{job_id}/recover", json={}).json()["job_id"]
    _wait(lambda: state(again) == "COMPLETED")
    newest = client.get(f"{API}/jobs").json()["jobs"][0]["batch"]
    assert (newest["record_count"], newest["records_done"], newest["next_record"]) == (1, 1, None)
    rewrite = client.get(f"{API}/jobs/{again}/rewrite").json()
    assert rewrite["page_indices"] == [0, 1, 2] and rewrite["source_changed"] is False


def test_every_record_asks_for_its_pens_and_goes_on_with_the_right_one(client: TestClient) -> None:
    config = {
        "regions": [_region("name", 30), _region("no", 60, pen_id="red")],
        "ink": {"enabled": True, "text_pen": "black"},
    }
    records = [
        {"row": 2, "label": "永和", "texts": {"name": "永和", "no": "001"}},
        {"row": 3, "label": "九年", "texts": {"name": "九年", "no": "002"}},
    ]
    layout = _layout(client, records, config=config, columns={"name": "姓名", "no": "编号"})
    assert [[run["pen"] for run in page["pen_runs"]] for page in layout["pages"]] == [[0, 1], [1, 0]]

    client.post(f"{API}/machine/connect", json={"port": "MOCK", "profile_id": "corexy_servo_a4", "mock": True})
    job_id = client.post(f"{API}/jobs", json={"layout_id": layout["layout_id"]}).json()["job_id"]

    def reach(job: str, state: str) -> dict[str, Any]:
        _wait(lambda: client.get(f"{API}/jobs/{job}").json()["job_state"] == state)
        return client.get(f"{API}/jobs/current").json()

    assert reach(job_id, "PEN_CHANGE")["active"]["pen"]["name"] == "红色"
    client.post(f"{API}/jobs/{job_id}/resume")
    # The next record goes on with the pen in the holder, so only the paper is changed.
    waiting = reach(job_id, "WAIT_PAPER")["active"]
    assert waiting["next_page_index"] == 1 and waiting["pen"]["name"] == "红色" and not waiting["pen_change"]
    client.post(f"{API}/jobs/{job_id}/paper-ready", json={"page_index": 1})
    reach(job_id, "PEN_CHANGE")
    client.post(f"{API}/machine/estop")

    point = client.get(f"{API}/jobs/current").json()["recoverable"]
    assert point["page_index"] == 1 and point["stroke_index"] == layout["pages"][1]["pen_runs"][0]["strokes"]
    assert point["record_title"].startswith("第 2 / 2 份「九年」") and point["pen"]["name"] == "黑色"
    client.post(f"{API}/machine/unlock")
    again = client.post(f"{API}/jobs/{job_id}/recover", json={}).json()["job_id"]
    reach(again, "COMPLETED")
    newest = client.get(f"{API}/jobs").json()["jobs"][0]
    assert newest["status"] == "completed" and newest["batch"]["records_done"] == 1


def test_characters_missing_from_a_list_can_go_on_a_supplement_sheet(client: TestClient) -> None:
    layout = _layout(client, _records(["永和", "龘和", "龘九"]))
    params = {"writer_id": LIN, "layout_id": layout["layout_id"]}
    missing = client.get(f"{API}/font-supplements/missing", params=params).json()["missing"]
    assert [(m["char"], m["count"]) for m in missing] == [("龘", 2)]


def test_two_sides_are_only_written_when_each_sheet_holds_one_record(client: TestClient) -> None:
    doc = client.post(f"{API}/documents/text", json={"title": "登记表", "text": "永和九年"}).json()
    config = {"regions": [_region("name", 200), _region("back", 30, page_scope="2")]}

    def layout_of(backs: list[str]) -> str:
        records = [
            {"row": i + 2, "label": back or "空", "texts": {"name": "永", "back": back}}
            for i, back in enumerate(backs)
        ]
        columns = {"name": "姓名", "back": "备注"}
        layout = _layout(client, records, doc_id=doc["doc_id"], config=config, columns=columns)
        assert len(layout["batch"]["template_pages"]) == layout["page_count"]
        return layout["layout_id"]

    client.post(f"{API}/machine/connect", json={"port": "MOCK", "profile_id": "corexy_servo_a4", "mock": True})
    client.post(f"{API}/machine/zero")
    for backs in (["九", "", "和"], ["", "九"]):
        refused = client.post(f"{API}/jobs", json={"layout_id": layout_of(backs), "duplex": True})
        assert (refused.status_code, refused.json()["error"]["code"]) == (409, "DUPLEX_WITH_BATCH")
    started = client.post(f"{API}/jobs", json={"layout_id": layout_of(["九", "和"]), "duplex": True})
    assert started.status_code == 201, started.text
    waiting = _wait(lambda: (client.get(f"{API}/jobs/current").json()["active"] or {}).get("next_sheet"))
    assert waiting["side"] == "front"
    client.post(f"{API}/jobs/{started.json()['job_id']}/abort")
