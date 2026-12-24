"""Writing only some strokes of a page, and several documents one after another (MockGrbl)."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path
import time
from typing import Any

from fastapi.testclient import TestClient
import pytest

from inkcraft.api.app import create_app
from inkcraft.config import Settings

ROOT = Path(__file__).resolve().parents[2]
API = "/api/v1"


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    settings = Settings(
        root_dir=ROOT,
        fonts_dir=ROOT / "fonts",
        data_dir=tmp_path / "data",
        frontend_dist_dir=tmp_path / "no_dist",
        mock_speed_multiplier=200.0,
    )
    with TestClient(create_app(settings)) as c:
        c.post(f"{API}/machine/connect", json={"port": "MOCK", "profile_id": "corexy_servo_a4", "mock": True})
        yield c


@pytest.fixture
def events(client: TestClient) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    client.app.state.ctx.event_bus.add_sync_listener(
        lambda env: out.append(env["data"]) if env["type"] == "job.event" else None
    )
    return out


def _wait(cond: Callable[[], Any], timeout_s: float = 40.0) -> Any:
    deadline = time.monotonic() + timeout_s
    while not (value := cond()):
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.01)
    return value


def _layout(
    client: TestClient, title: str = "t", pages: int = 1, text: str = "永和九年",
    ink: dict[str, Any] | None = None, pen_ids: tuple[str | None, ...] = (None,),
) -> str:
    doc = client.post(f"{API}/documents/text", json={"title": title, "text": "永"}).json()
    regions = [
        {
            "region_id": f"r{n}_{k}", "role": "field", "text": text, "page_scope": str(n),
            "x_mm": 30, "y_mm": 60 + 30 * k, "width_mm": 80, "height_mm": 20, "pen_id": pen_id,
        }
        for n in range(1, pages + 1)
        for k, pen_id in enumerate(pen_ids)
    ]
    r = client.post(f"{API}/layouts", json={"doc_id": doc["doc_id"], "config": {"regions": regions, "ink": ink or {}}}).json()
    _wait(lambda: client.get(f"{API}/tasks/{r['task_id']}").json()["state"] == "done")
    return r["layout_id"]


def _strokes(client: TestClient, layout_id: str) -> list[list[float]]:
    page = client.get(f"{API}/layouts/{layout_id}/pages/0/paths").json()
    return [s["pts"] for s in page["strokes"] if len(s["pts"]) >= 4]


def _state(client: TestClient, job_id: str) -> str:
    return client.get(f"{API}/jobs/{job_id}").json()["job_state"]


def _finish(client: TestClient, job_id: str) -> None:
    def done() -> bool:
        state = _state(client, job_id)
        assert state in ("STREAMING", "WAIT_PAPER", "COMPLETED"), state
        if state == "WAIT_PAPER":
            following = client.get(f"{API}/jobs/{job_id}").json()["next_page_index"]
            client.post(f"{API}/jobs/{job_id}/paper-ready", json={"page_index": following})
        return state == "COMPLETED"

    _wait(done)
    _wait(lambda: client.get(f"{API}/machine/status").json()["machine_state"] == "IDLE")


def _auto_zero(client: TestClient) -> None:
    _change_profile(
        client, auto_zero_on_start=True, sleep_after_job=True, paper_change_pos_mm={"x": 40, "y": 50}
    )


def _change_profile(client: TestClient, **values: Any) -> None:
    profiles = client.get(f"{API}/machine/profiles").json()["profiles"]
    profile = next(p for p in profiles if p["profile_id"] == "corexy_servo_a4")
    profile |= values
    r = client.put(f"{API}/machine/profiles/{profile['profile_id']}", json=profile)
    assert r.status_code == 200, r.text
    client.post(f"{API}/machine/connect", json={"port": "MOCK", "profile_id": "corexy_servo_a4", "mock": True})


def _sent(client: TestClient) -> list[str]:
    lines: list[str] = []
    client.app.state.ctx.event_bus.add_sync_listener(
        lambda env: lines.append(env["data"]["line"])
        if env["type"] == "serial.log" and env["data"]["dir"] == "tx"
        else None
    )
    return lines


# ---------------------------------------------------------------------------
# Only some strokes
# ---------------------------------------------------------------------------


def test_a_selection_writes_only_its_strokes(client: TestClient) -> None:
    layout_id = _layout(client)
    strokes = _strokes(client, layout_id)
    chosen = [2, 3, 7]
    r = client.post(
        f"{API}/jobs", json={"layout_id": layout_id, "page_indices": [0], "selection": [7, 3, 2, 3]}
    )
    assert r.status_code == 201, r.text
    job = client.app.state.ctx.machine._job
    starts = list(job.current_compiled.stroke_start_xy.values())
    assert starts == [(pytest.approx(strokes[i][0], abs=0.01), pytest.approx(strokes[i][1], abs=0.01)) for i in chosen]
    _finish(client, r.json()["job_id"])

    shown = client.get(f"{API}/jobs").json()["jobs"][0]
    assert shown["partial"] is True and shown["status"] == "completed"
    again = client.get(f"{API}/jobs/{r.json()['job_id']}/rewrite").json()
    assert again["selection"] == chosen


def test_an_interrupted_selection_goes_on_within_itself(client: TestClient) -> None:
    layout_id = _layout(client, text="永和九年岁在癸丑")
    chosen = list(range(5, 25))
    client.app.state.ctx.machine._transport.speed_multiplier = 5.0
    job_id = client.post(
        f"{API}/jobs", json={"layout_id": layout_id, "page_indices": [0], "selection": chosen}
    ).json()["job_id"]
    _wait(lambda: ((client.get(f"{API}/jobs/{job_id}").json()["progress"] or {}).get("stroke_index") or 0) >= 6)
    assert client.get(f"{API}/jobs/current").json()["active"]["selection"] == chosen
    client.post(f"{API}/jobs/{job_id}/abort")
    _wait(lambda: client.get(f"{API}/machine/status").json()["machine_state"] == "IDLE")

    rest = client.get(f"{API}/jobs/current").json()["recoverable"]
    assert rest["selection"] == chosen and rest["stroke_total"] <= len(chosen)
    assert 0 < rest["stroke_index"] < rest["stroke_total"]
    strokes = _strokes(client, layout_id)
    moved = client.post(
        f"{API}/machine/move-to-start",
        json={"layout_id": layout_id, "page_index": 0, "stroke_index": 0},
    ).json()
    assert moved["target"]["x"] == pytest.approx(strokes[5][0], abs=0.01)
    r = client.post(f"{API}/jobs/{job_id}/recover", json={})
    assert r.status_code == 201, r.text
    client.app.state.ctx.machine._transport.speed_multiplier = 200.0
    _finish(client, r.json()["job_id"])


def test_the_frame_follows_the_selection(client: TestClient) -> None:
    layout_id = _layout(client)
    pts = _strokes(client, layout_id)[4]
    r = client.post(f"{API}/machine/frame", json={"layout_id": layout_id, "page_index": 0, "selection": [4]})
    assert r.json()["bbox"] == pytest.approx([min(pts[::2]), min(pts[1::2]), max(pts[::2]), max(pts[1::2])])


@pytest.mark.parametrize("selection", [[], [100000], [-1]])
def test_a_wrong_selection_never_starts(client: TestClient, selection: list[int]) -> None:
    layout_id = _layout(client)
    r = client.post(f"{API}/jobs", json={"layout_id": layout_id, "page_indices": [0], "selection": selection})
    assert r.status_code == 422
    assert client.get(f"{API}/machine/status").json()["machine_state"] == "IDLE"


def test_a_selection_is_for_a_single_page(client: TestClient) -> None:
    layout_id = _layout(client, pages=2)
    r = client.post(f"{API}/jobs", json={"layout_id": layout_id, "selection": [0]})
    assert r.json()["error"]["code"] == "SELECTION_NEEDS_ONE_PAGE"


def test_a_selection_keeps_the_zero_point_of_the_page(client: TestClient) -> None:
    _auto_zero(client)
    layout_id = _layout(client)
    sent = _sent(client)
    _finish(client, client.post(f"{API}/jobs", json={"layout_id": layout_id}).json()["job_id"])
    assert sum("G92" in line for line in sent) == 1
    client.app.state.ctx.machine._set_work_zero("set", "test")  # Sleeping has lost it.
    r = client.post(f"{API}/jobs", json={"layout_id": layout_id, "page_indices": [0], "selection": [0]})
    _finish(client, r.json()["job_id"])
    assert sum("G92" in line for line in sent) == 1


def test_a_selection_does_not_replace_the_files_of_the_page(client: TestClient) -> None:
    layout_id = _layout(client)
    whole = client.get(f"{API}/layouts/{layout_id}/pages/0/gcode").text
    r = client.post(f"{API}/jobs", json={"layout_id": layout_id, "page_indices": [0], "selection": [0]})
    _finish(client, r.json()["job_id"])
    stored = client.app.state.ctx.layout_dir(layout_id) / "pages" / "0.gcode"
    assert stored.read_text(encoding="utf-8") == whole


def test_a_selection_for_another_pen_meets_what_is_on_the_paper(client: TestClient) -> None:
    """The nib offsets still count from the pen the page was zeroed with, not from the first one now."""
    pens = [{"pen_id": "a", "name": "黑", "color": "#000000"}, {"pen_id": "b", "name": "红", "color": "#ff0000"}]
    _change_profile(client, pen_offsets_mm={"b": {"x": 1.5, "y": -0.5}})
    layout_id = _layout(client, pages=1, ink={"enabled": True, "pens": pens}, pen_ids=("a", "b"))
    client.post(f"{API}/jobs", json={"layout_id": layout_id})
    job = client.app.state.ctx.machine._job
    whole = job.current_compiled
    _wait(lambda: _state(client, job.job_id) == "PEN_CHANGE")
    client.post(f"{API}/jobs/{job.job_id}/resume")
    _finish(client, job.job_id)

    second = whole.pen_runs[1].first_stroke
    drawable = [s["pen"] for s in client.get(f"{API}/layouts/{layout_id}/pages/0/paths").json()["strokes"]]
    chosen = [i for i, pen in enumerate(drawable) if pen == drawable[-1]]
    client.post(f"{API}/jobs", json={"layout_id": layout_id, "page_indices": [0], "selection": chosen})
    part = client.app.state.ctx.machine._job.current_compiled
    assert part.stroke_start_xy[0] == whole.stroke_start_xy[second]


# ---------------------------------------------------------------------------
# Queue
# ---------------------------------------------------------------------------


def _add(client: TestClient, layout_id: str, pages: list[int] | None = None, **body: Any) -> dict[str, Any]:
    r = client.post(f"{API}/queue", json={"layout_id": layout_id, "page_indices": pages or [0], **body})
    assert r.status_code == 201, r.text
    return r.json()


def _statuses(client: TestClient) -> list[str]:
    return [i["status"] for i in client.get(f"{API}/queue").json()["items"]]


def test_documents_are_written_one_after_another(client: TestClient, events: list[dict[str, Any]]) -> None:
    _add(client, _layout(client, "甲"))
    queue = _add(client, _layout(client, "乙", pages=2), [0, 1])
    first, second = queue["items"]
    assert queue["next_item_id"] == first["item_id"]

    r = client.post(f"{API}/queue/{second['item_id']}/start")
    assert r.json()["error"]["code"] == "QUEUE_CHANGED"

    job = client.post(f"{API}/queue/{first['item_id']}/start").json()
    _finish(client, job["job_id"])
    # It waits for the operator to change the paper.
    assert _statuses(client) == ["done", "waiting"]
    done = next(e for e in events if e["event"] == "job_done")
    assert done["next_in_queue"].startswith("乙")
    assert "乙" in client.get(f"{API}/machine/status").json()["attention"]["message"]

    job = client.post(f"{API}/queue/{second['item_id']}/start").json()
    _finish(client, job["job_id"])
    assert _statuses(client) == ["done", "done"]
    assert events[-1]["event"] == "job_done" and events[-1]["next_in_queue"] is None
    # A new round begins with an empty list.
    assert len(_add(client, first["layout_id"])["items"]) == 1


def test_the_next_document_keeps_the_zero_point_and_the_motors_on(client: TestClient) -> None:
    _auto_zero(client)
    layout_id = _layout(client)
    _add(client, layout_id)
    queue = _add(client, layout_id)
    assert queue["keeps_zero"] is False
    sent = _sent(client)
    _finish(client, client.post(f"{API}/queue/{queue['items'][0]['item_id']}/start").json()["job_id"])
    assert client.get(f"{API}/queue").json()["keeps_zero"] is True
    assert not any("$SLP" in line for line in sent)
    _finish(client, client.post(f"{API}/queue/{queue['items'][1]['item_id']}/start").json()["job_id"])
    assert sum("G92" in line for line in sent) == 1
    _wait(lambda: any("$SLP" in line for line in sent))


def test_a_stopped_document_counts_as_written_once_it_was_continued(client: TestClient) -> None:
    queue = _add(client, _layout(client, text="永和九年岁在癸丑"))
    _add(client, _layout(client, "乙"))
    client.app.state.ctx.machine._transport.speed_multiplier = 5.0
    job_id = client.post(f"{API}/queue/{queue['items'][0]['item_id']}/start").json()["job_id"]
    assert client.delete(f"{API}/queue/{queue['items'][0]['item_id']}").status_code == 409
    _wait(lambda: ((client.get(f"{API}/jobs/{job_id}").json()["progress"] or {}).get("stroke_index") or 0) >= 6)
    client.post(f"{API}/jobs/{job_id}/abort")
    _wait(lambda: client.get(f"{API}/machine/status").json()["machine_state"] == "IDLE")
    assert _statuses(client) == ["stopped", "waiting"]
    client.app.state.ctx.machine._transport.speed_multiplier = 200.0
    _finish(client, client.post(f"{API}/jobs/{job_id}/recover", json={}).json()["job_id"])
    assert _statuses(client) == ["done", "waiting"]


def test_order_removal_and_writing_again(client: TestClient) -> None:
    layout_id = _layout(client)
    for _ in range(3):
        queue = _add(client, layout_id)
    a, b, c = (i["item_id"] for i in queue["items"])
    r = client.put(f"{API}/queue/order", json={"item_ids": [c, a, b]}).json()
    assert [i["item_id"] for i in r["items"]] == [c, a, b] and r["next_item_id"] == c
    assert client.put(f"{API}/queue/order", json={"item_ids": [a, b]}).status_code == 409
    _finish(client, client.post(f"{API}/queue/{c}/start").json()["job_id"])
    assert client.post(f"{API}/queue/{c}/again").json()["next_item_id"] == c
    assert len(client.delete(f"{API}/queue/{a}").json()["items"]) == 2
    _finish(client, client.post(f"{API}/queue/{c}/start").json()["job_id"])
    assert [i["item_id"] for i in client.delete(f"{API}/queue/done").json()["items"]] == [b]


def test_an_item_that_could_not_start_still_waits(client: TestClient) -> None:
    item = _add(client, _layout(client))["items"][0]
    client.post(f"{API}/machine/disconnect")
    assert client.post(f"{API}/queue/{item['item_id']}/start").status_code == 409
    assert _statuses(client) == ["waiting"]


def test_queued_layouts_are_not_cleaned_up(client: TestClient) -> None:
    kept, unused = _layout(client, "甲"), _layout(client, "乙")
    _add(client, kept)
    removable = client.app.state.ctx.db.list_removable_layouts(keep_recent=0, unused_since="2999-01-01T00:00:00Z")
    assert removable == [unused]
