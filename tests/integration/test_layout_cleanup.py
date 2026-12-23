"""Cleaning up old layouts: what is kept, what is removed, and what happens when things go wrong."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import threading
import time
from typing import Any

from fastapi.testclient import TestClient
import pytest

from inkcraft.api.app import create_app
from inkcraft.api.schemas import LayoutConfig, PageStats
from inkcraft.config import Settings
from inkcraft.core import layout_cleanup
from inkcraft.core.layout_cleanup import KEEP_RECENT, SETTINGS_FILE

API = "/api/v1"
ROOT = Path(__file__).resolve().parents[2]
SUFFIXES = ("page.json", "json", "f32", "f32.headers.json", "gcode", "lmap")

PAGE = {"width_mm": 210.0, "height_mm": 297.0, "bbox": [0.0, 0.0, 1.0, 1.0], "stats": PageStats().model_dump()}


def _settings(tmp_path: Path) -> Settings:
    return Settings(
        root_dir=ROOT,
        fonts_dir=ROOT / "fonts",
        data_dir=tmp_path / "data",
        frontend_dist_dir=tmp_path / "no_dist",
        mock_speed_multiplier=50.0,
    )


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    with TestClient(create_app(_settings(tmp_path))) as c:
        yield c


def _until(cond: Callable[[], bool], timeout_s: float = 20.0) -> None:
    deadline = time.monotonic() + timeout_s
    while not cond():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.01)


def _ago(hours: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _put(client: TestClient, layout_id: str, hours: float, *, doc_id: str = "doc_demo", pages: int = 2) -> Path:
    """Store a layout last used ``hours`` ago, without the cost of composing one."""
    ctx = client.app.state.ctx
    folder = ctx.settings.layouts_dir / layout_id
    (folder / "pages").mkdir(parents=True)
    (folder / "meta.json").write_text("{}", encoding="utf-8")
    for page in range(pages):
        for suffix in SUFFIXES:
            (folder / "pages" / f"{page}.{suffix}").write_text("{}".ljust(100), encoding="utf-8")
    ctx.db.save_layout(
        layout_id=layout_id,
        doc_id=doc_id,
        writer_id=ctx.writers.active_writer_id or "builtin",
        cache_key=f"key_{layout_id}",
        config_dict=LayoutConfig().model_dump(mode="json"),
        page_count=pages,
        summary_pages=[{**PAGE, "page_index": i} for i in range(pages)],
    )
    _sql(client, "UPDATE layouts SET created_at = ?, last_used_at = NULL WHERE layout_id = ?", _ago(hours), layout_id)
    return folder


def _fill(client: TestClient, count: int = KEEP_RECENT, hours: float = 5) -> None:
    """Newer layouts, so that those under test are no longer among the most recent ones."""
    _put(client, "ly_recent000", hours, pages=0)
    db = client.app.state.ctx.db
    with db._lock:
        db._conn.executemany(
            """
            INSERT INTO layouts (layout_id, doc_id, writer_id, cache_key, config_json, page_count, summary_json, created_at)
            SELECT ?, doc_id, writer_id, ?, config_json, 0, '[]', created_at FROM layouts WHERE layout_id = 'ly_recent000'
            """,
            [(f"ly_recent{i:03d}", f"key_{i}") for i in range(1, count)],
        )
        db._conn.commit()


def _sql(client: TestClient, statement: str, *args: Any) -> list[Any]:
    db = client.app.state.ctx.db
    with db._lock:
        rows = db._conn.execute(statement, args).fetchall()
        db._conn.commit()
        return rows


def _job(client: TestClient, job_id: str, layout_id: str, state: str) -> None:
    client.app.state.ctx.db.create_job(
        job_id=job_id, layout_id=layout_id, profile_id="p", state=state, page_indices=[0]
    )


def _status(client: TestClient) -> dict[str, Any]:
    r = client.get(f"{API}/storage/layouts")
    assert r.status_code == 200, r.text
    return r.json()


def _clean(client: TestClient) -> dict[str, Any]:
    r = client.post(f"{API}/storage/layouts/clean")
    assert r.status_code == 200, r.text
    return r.json()


def _switch(client: TestClient, on: bool) -> dict[str, Any]:
    r = client.put(f"{API}/storage/settings", json={"auto_clean_layouts": on})
    assert r.status_code == 200, r.text
    return r.json()


# ---------------------------------------------------------------------------
# What is kept
# ---------------------------------------------------------------------------


def test_removes_only_what_is_neither_recent_nor_referenced(client: TestClient) -> None:
    old = _put(client, "ly_old", 100)
    referenced = {}
    for state in ("COMPLETED", "ABORTED", "FAILED", "STREAMING", "PAUSED", "WAIT_PAPER", "PEN_CHANGE"):
        referenced[state] = _put(client, f"ly_{state}", 200)
        _job(client, f"job_{state}", f"ly_{state}", state)
    _fill(client)

    assert (_status(client)["cleanable_count"], _status(client)["cleanable_bytes"]) == (1, 2 + 1200)
    result = _clean(client)
    assert (result["cleaned"], result["failed"], result["freed_bytes"]) == (1, 0, 1202)
    assert result["status"]["cleanable_count"] == 0
    assert not old.exists()
    assert all((folder / "pages" / "1.f32").is_file() for folder in referenced.values())
    assert client.get(f"{API}/layouts/ly_recent000").status_code == 200
    # Documents stay, and there is nothing left to do.
    assert client.get(f"{API}/documents/doc_demo").status_code == 200
    assert _clean(client)["cleaned"] == 0


def test_most_recent_layouts_stay_however_old(client: TestClient) -> None:
    _fill(client, KEEP_RECENT + 3, hours=1000)
    assert _status(client)["cleanable_count"] == 3


def test_layout_used_within_the_last_hour_stays(client: TestClient) -> None:
    folder = _put(client, "ly_open", 0.5)
    _fill(client, hours=0.1)
    assert _status(client)["cleanable_count"] == 0
    assert _clean(client)["cleaned"] == 0
    assert folder.exists()


@pytest.mark.parametrize(
    "path", ["", "/pages/0/paths?format=f32"], ids=["open", "canvas"]
)
def test_looking_at_a_layout_keeps_it(client: TestClient, path: str) -> None:
    folder = _put(client, "ly_open", 100)
    _fill(client)
    assert _status(client)["cleanable_count"] == 1
    client.get(f"{API}/layouts/ly_open{path}")
    result = _clean(client)
    assert folder.exists()
    assert result["cleaned"] == 1  # the one it pushed out of the most recent ones


def test_layout_offered_by_an_ai_assistant_stays(client: TestClient) -> None:
    folder = _put(client, "ly_offer", 100)
    assert client.post(f"{API}/handoff", json={"layout_id": "ly_offer"}).status_code == 201
    _sql(client, "UPDATE layouts SET last_used_at = NULL WHERE layout_id = 'ly_offer'")
    _fill(client)
    assert _clean(client)["cleaned"] == 0
    assert folder.exists()


def test_layout_that_could_not_be_made_again_stays(client: TestClient) -> None:
    kept = [_put(client, "ly_nodoc", 100, doc_id="doc_deleted"), _put(client, "ly_nofont", 100)]
    _sql(client, "UPDATE layouts SET writer_id = 'gone' WHERE layout_id = 'ly_nofont'")
    kept.append(_put(client, "ly_config", 100))
    _sql(client, "UPDATE layouts SET config_json = '{\"mode\": \"unknown\"}' WHERE layout_id = 'ly_config'")
    # Something a later version stores with the layout and this version knows nothing about.
    kept.append(_put(client, "ly_later", 100))
    _sql(client, "ALTER TABLE layouts ADD COLUMN later_json TEXT")
    _sql(client, "UPDATE layouts SET later_json = '{}' WHERE layout_id = 'ly_later'")
    kept.append(_put(client, "ly_copybook", 100, doc_id="__copybook__"))
    regions_only = _put(client, "ly_regions", 100, doc_id="__regions_only__")
    _fill(client)

    assert _clean(client)["cleaned"] == 1
    assert all(folder.exists() for folder in kept)
    assert not regions_only.exists()


def test_layout_filled_in_from_a_name_list_stays(client: TestClient) -> None:
    """The document and settings give only the empty form; the list is stored with the layout alone."""
    batch, plain = _put(client, "ly_batch", 100), _put(client, "ly_plain", 100)
    _fill(client)
    _sql(client, "UPDATE layouts SET batch_json = '{}' WHERE layout_id = 'ly_batch'")
    assert _clean(client)["cleaned"] == 1
    assert (batch / "meta.json").is_file()
    assert not plain.exists()


def test_only_the_last_breakpoint_of_each_job_is_kept(client: TestClient) -> None:
    db = client.app.state.ctx.db
    for job in ("job_a", "job_b"):
        _put(client, f"ly_{job}", 100)
        _job(client, job, f"ly_{job}", "STREAMING")
        for stroke in (5, 10, 15):
            db.save_checkpoint(job_id=job, page_index=0, stroke_index=stroke, line_acked=stroke)
    _clean(client)
    assert _sql(client, "SELECT COUNT(*) FROM job_checkpoints")[0][0] == 2
    assert db.get_latest_checkpoint("job_a")["stroke_index"] == 15
    assert db.get_latest_checkpoint("job_b")["stroke_index"] == 15


# ---------------------------------------------------------------------------
# Races and failures
# ---------------------------------------------------------------------------


def test_layout_that_comes_into_use_during_cleanup_stays(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Chosen for removal, then written or opened before its turn comes."""
    for name in ("ly_a", "ly_b", "ly_c"):
        _put(client, name, 100)
    _fill(client)
    ctx = client.app.state.ctx
    chosen = ctx.layout_cleanup._candidates

    def then_used() -> Any:
        monkeypatch.setattr(ctx.layout_cleanup, "_candidates", chosen)
        found = list(chosen())
        assert {c.layout_id for c in found} == {"ly_a", "ly_b", "ly_c"}
        _job(client, "job_new", "ly_a", "PREPARING")
        assert client.get(f"{API}/layouts/ly_b").status_code == 200
        return found

    monkeypatch.setattr(ctx.layout_cleanup, "_candidates", then_used)
    assert _clean(client)["cleaned"] == 1
    layouts = ctx.settings.layouts_dir
    assert (layouts / "ly_a" / "meta.json").exists() and (layouts / "ly_b" / "meta.json").exists()
    assert not (layouts / "ly_c").exists()


def test_files_that_cannot_be_deleted_are_reported_and_retried(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    stuck, fine = _put(client, "ly_stuck", 100), _put(client, "ly_fine", 100)
    _fill(client)
    unlink = Path.unlink

    def refuse(self: Path, missing_ok: bool = False) -> None:
        if self.name == "1.f32" and self.parent.parent.name == "ly_stuck":
            raise PermissionError("in use")
        unlink(self, missing_ok=missing_ok)

    with monkeypatch.context() as m:
        m.setattr(Path, "unlink", refuse)
        result = _clean(client)
    assert (result["cleaned"], result["failed"]) == (1, 1)
    assert result["freed_bytes"] == 1202 + 1102
    assert (result["status"]["cleanable_count"], result["status"]["cleanable_bytes"]) == (1, 100)
    assert not fine.exists() and stuck.exists()
    # Already incomplete, so it is never offered as a layout again.
    assert client.get(f"{API}/layouts/ly_stuck").json()["error"]["code"] == "LAYOUT_CLEANED"

    result = _clean(client)
    assert (result["cleaned"], result["failed"], result["freed_bytes"]) == (1, 0, 100)
    assert not stuck.exists()


def test_crash_midway_is_finished_next_time(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    folder = _put(client, "ly_old", 100)
    _fill(client)
    cleanup = client.app.state.ctx.layout_cleanup

    def crash(*_: Any) -> Any:
        raise RuntimeError("power cut")

    with monkeypatch.context() as m:
        m.setattr(cleanup, "_delete_files", crash)
        with pytest.raises(RuntimeError):
            cleanup.clean()
    assert folder.exists()
    assert _clean(client)["cleaned"] == 1
    assert not folder.exists()


def test_other_files_and_links_are_left_alone(client: TestClient, tmp_path: Path) -> None:
    own_note = _put(client, "ly_note", 100) / "note.txt"
    own_note.write_text("mine", encoding="utf-8")
    stray = client.app.state.ctx.settings.layouts_dir / "not_in_database"
    stray.mkdir()
    linked = _put(client, "ly_link", 100)
    outside = tmp_path / "outside"
    linked.rename(outside)
    try:
        linked.symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("links need extra rights here")
    _fill(client)
    assert _clean(client)["cleaned"] == 1
    assert own_note.read_text(encoding="utf-8") == "mine" and stray.is_dir()
    assert (outside / "meta.json").is_file() and (outside / "pages" / "0.f32").is_file()


def test_simultaneous_requests_share_one_run(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    for i in range(3):
        _put(client, f"ly_old{i}", 100)
    _fill(client)
    cleanup = client.app.state.ctx.layout_cleanup
    delete, entered, go = cleanup._delete_files, threading.Event(), threading.Event()
    deleted: list[str] = []

    def slow(layout_id: str, pages: int) -> Any:
        deleted.append(layout_id)
        entered.set()
        assert go.wait(20)
        return delete(layout_id, pages)

    monkeypatch.setattr(cleanup, "_delete_files", slow)
    waiting = 0
    wait_for = cleanup._state.wait_for

    def counted(*args: Any, **kwargs: Any) -> Any:
        nonlocal waiting
        waiting += 1
        return wait_for(*args, **kwargs)

    monkeypatch.setattr(cleanup._state, "wait_for", counted)
    results: list[Any] = []
    automatic = threading.Thread(target=lambda: results.append(cleanup.clean(automatic=True)))
    automatic.start()
    assert entered.wait(20)
    manual = [threading.Thread(target=lambda: results.append(cleanup.clean())) for _ in range(2)]
    for t in manual:
        t.start()
    _until(lambda: waiting == 2)
    # Other requests, the E-Stop included, are answered meanwhile.
    assert client.post(f"{API}/machine/estop").status_code == 200
    go.set()
    for t in (automatic, *manual):
        t.join(20)
    assert sorted(deleted) == ["ly_old0", "ly_old1", "ly_old2"]
    assert [(r.cleaned, r.failed) for r in results] == [(3, 0)] * 3


def test_nothing_is_removed_while_writing(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    old = [_put(client, f"ly_old{i}", 100) for i in range(2)]
    _fill(client)
    ctx = client.app.state.ctx
    writing = True
    monkeypatch.setattr(ctx.machine, "is_busy_with_job", lambda: writing)
    monkeypatch.setattr(ctx.layout_cleanup, "_is_writing", lambda: writing)
    assert _status(client)["writing"] is True
    r = client.post(f"{API}/storage/layouts/clean")
    assert (r.status_code, r.json()["error"]["code"]) == (409, "JOB_ACTIVE")
    ctx.layout_cleanup.clean(automatic=True)
    assert all(folder.exists() for folder in old)

    # Writing that starts during a cleanup stops it after the layout it is at.
    writing = False
    delete = ctx.layout_cleanup._delete_files

    def start_writing(layout_id: str, pages: int) -> Any:
        nonlocal writing
        writing = True
        return delete(layout_id, pages)

    monkeypatch.setattr(ctx.layout_cleanup, "_delete_files", start_writing)
    result = _clean(client)
    assert (result["cleaned"], result["interrupted"]) == (1, True)
    assert sum(folder.exists() for folder in old) == 1


# ---------------------------------------------------------------------------
# The switch
# ---------------------------------------------------------------------------


def test_switch_is_on_at_first_and_off_means_nothing_is_removed(tmp_path: Path) -> None:
    with TestClient(create_app(_settings(tmp_path))) as c:
        assert _status(c)["auto_clean_layouts"] is True
        folder = _put(c, "ly_old", 100)
        _fill(c)
        assert _switch(c, False)["auto_clean_layouts"] is False
        assert c.app.state.ctx.layout_cleanup.clean(automatic=True).cleaned == 0
        assert folder.exists()
    with TestClient(create_app(_settings(tmp_path))) as c:  # after a restart
        assert _status(c)["auto_clean_layouts"] is False
        c.app.state.ctx.layout_cleanup.clean(automatic=True)
        assert folder.exists()
        _switch(c, True)
        # Resumes by itself, without waiting for the next round.
        _until(lambda: not folder.exists())


def test_button_works_while_the_switch_is_off(client: TestClient) -> None:
    folder = _put(client, "ly_old", 100)
    _fill(client)
    assert _switch(client, False)["cleanable_count"] == 1
    assert _clean(client)["cleaned"] == 1
    assert not folder.exists()
    assert _status(client)["auto_clean_layouts"] is False


def test_switching_off_stops_a_running_cleanup(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    folders = [_put(client, f"ly_old{i}", 100) for i in range(3)]
    _fill(client)
    cleanup = client.app.state.ctx.layout_cleanup
    delete, entered, go = cleanup._delete_files, threading.Event(), threading.Event()

    def slow(layout_id: str, pages: int) -> Any:
        entered.set()
        assert go.wait(20)
        return delete(layout_id, pages)

    monkeypatch.setattr(cleanup, "_delete_files", slow)
    run = threading.Thread(target=lambda: cleanup.clean(automatic=True))
    run.start()
    assert entered.wait(20)
    off = threading.Thread(target=lambda: _switch(client, False))
    off.start()
    _until(lambda: not cleanup.enabled)
    go.set()
    off.join(20)
    left = [folder for folder in folders if folder.exists()]
    run.join(20)
    assert left and [folder for folder in folders if folder.exists()] == left


@pytest.mark.parametrize("content", ["{broken", "[]", '{"auto_clean_layouts": "yes"}', "{}"])
def test_unreadable_setting_counts_as_off(tmp_path: Path, content: str) -> None:
    settings = _settings(tmp_path)
    settings.data_dir.mkdir(parents=True)
    (settings.data_dir / SETTINGS_FILE).write_text(content, encoding="utf-8")
    with TestClient(create_app(settings)) as c:
        folder = _put(c, "ly_old", 100)
        _fill(c)
        assert _status(c)["auto_clean_layouts"] is False
        c.app.state.ctx.layout_cleanup.clean(automatic=True)
        assert folder.exists()
        _switch(c, True)
    assert json.loads((settings.data_dir / SETTINGS_FILE).read_text(encoding="utf-8")) == {
        "auto_clean_layouts": True
    }


def test_setting_that_cannot_be_saved_does_not_change(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    def full(*_: Any) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(layout_cleanup, "write_json", full)
    r = client.put(f"{API}/storage/settings", json={"auto_clean_layouts": False})
    assert (r.status_code, r.json()["error"]["code"]) == (500, "SETTINGS_NOT_SAVED")
    assert _status(client)["auto_clean_layouts"] is True


# ---------------------------------------------------------------------------
# Afterwards
# ---------------------------------------------------------------------------


def test_cleaned_layout_says_so_and_can_be_made_again(client: TestClient) -> None:
    body = {"doc_id": None, "config": {"regions": [{
        "region_id": "r", "role": "field", "text": "永和", "x_mm": 30, "y_mm": 30, "width_mm": 60, "height_mm": 20,
    }]}}

    def compose() -> str:
        r = client.post(f"{API}/layouts", json=body).json()
        _until(lambda: client.get(f"{API}/tasks/{r['task_id']}").json()["state"] == "done", 60)
        return r["layout_id"]

    first = compose()
    assert compose() == first
    before = client.get(f"{API}/layouts/{first}/pages/0/paths").json()
    _sql(client, "UPDATE layouts SET created_at = ?, last_used_at = NULL", _ago(100))
    _fill(client)
    assert _clean(client)["cleaned"] == 1

    base = f"{API}/layouts/{first}"
    target = {"layout_id": first, "page_index": 0}
    for r in (
        client.get(base),
        client.get(f"{base}/pages/0/paths?format=f32"),
        client.get(f"{base}/pages/0/paths?format=json"),
        client.get(f"{base}/pages/0/gcode"),
        client.post(f"{API}/jobs", json={"layout_id": first}),
        client.post(f"{API}/machine/frame", json=target),
        client.post(f"{API}/machine/move-to-start", json=target),
    ):
        assert (r.status_code, r.json()["error"]["code"]) == (410, "LAYOUT_CLEANED"), r.text
        assert "重新排版" in r.json()["error"]["message"]
    assert not (client.app.state.ctx.settings.layouts_dir / first).exists()

    again = compose()
    assert again != first
    after = client.get(f"{API}/layouts/{again}/pages/0/paths").json()
    assert {**after, "layout_id": first} == before


def test_reopening_from_the_cache_counts_as_use(client: TestClient) -> None:
    """The same settings again: the stored layout is reused, so it must not go right after."""
    ctx = client.app.state.ctx
    _put(client, "ly_cached", 100)
    assert ctx.db.use_layout("ly_cached") is True
    _fill(client)
    assert _clean(client)["cleaned"] == 1
    assert (ctx.settings.layouts_dir / "ly_cached").exists()


def test_page_files_match_what_the_program_writes(client: TestClient) -> None:
    """A new kind of page file must be added to the cleanup, or it would be left behind."""
    body = {"doc_id": "doc_demo", "config": {}}
    r = client.post(f"{API}/layouts", json=body).json()
    _until(lambda: client.get(f"{API}/tasks/{r['task_id']}").json()["state"] == "done", 100)
    assert client.get(f"{API}/layouts/{r['layout_id']}/pages/0/gcode").status_code == 200
    folder = client.app.state.ctx.settings.layouts_dir / r["layout_id"]
    pages = client.get(f"{API}/layouts/{r['layout_id']}").json()["page_count"]
    written = {os.path.relpath(p, folder) for p in folder.rglob("*") if p.is_file()}
    known = {os.path.relpath(p, folder) for p in layout_cleanup.layout_files(folder, pages)}
    assert written <= known
