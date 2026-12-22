"""Supplementing a font through the REST API, up to the layout that uses the new glyphs.

The scans are synthetic (standard strokes drawn onto the printed sheet), so this covers the flow and
the font handling, not how well real handwriting is recognised.
"""

from __future__ import annotations

from pathlib import Path
import shutil
import tempfile
import time
from typing import Any, Iterator

from PIL import Image, ImageDraw
from fastapi.testclient import TestClient
import pytest

from hwbuilder.sheet_gen import SheetManifest, page_id_boxes_mm
from hwfont_sdk import HwFontMeta, HwFontReader, HwFontWriter
from inkcraft.api.app import create_app
from inkcraft.api.routes import font_supplement
from inkcraft.config import Settings
from supplement_helpers import LINE, dump, make_font, scan

ROOT = Path(__file__).resolve().parents[2]
API = "/api/v1"
DEMO = "11111111-1111-4111-8111-111111111101"


def _settings(tmp: Path) -> Settings:
    return Settings(root_dir=ROOT, fonts_dir=tmp / "fonts", data_dir=tmp / "data", frontend_dist_dir=tmp / "none",
                    mock_speed_multiplier=200.0)  # fmt: skip


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    make_font(tmp_path / "fonts" / "mine.hwfont", "永和九年，。")
    shutil.copy(ROOT / "fonts" / "lin_kaishu.hwfont", tmp_path / "fonts")
    with TestClient(create_app(_settings(tmp_path))) as c:
        c.post(f"{API}/writers/active", json={"writer_id": "w1"})
        yield c


def _wait(client: TestClient, task_id: str) -> dict[str, Any]:
    deadline = time.monotonic() + 60
    while (task := client.get(f"{API}/tasks/{task_id}").json())["state"] not in ("done", "failed"):
        assert time.monotonic() < deadline, task
        time.sleep(0.05)
    assert task["state"] == "done", task
    return task["result"]


def _sheet(client: TestClient, chars: str, writer_id: str = "w1", repeats: int = 1) -> dict[str, Any]:
    r = client.post(f"{API}/font-supplements/sheets", json={"writer_id": writer_id, "chars": chars, "repeats": repeats})
    assert r.status_code == 200, r.text
    return r.json()["sheet"]


def _scan(client: TestClient, tmp: Path, sheet: dict[str, Any], leave_blank: str = "") -> dict[str, Any]:
    folder = tmp / "data" / "font_builder" / "sheets" / sheet["sheet_id"]
    manifest = SheetManifest.load(folder / "manifest.json")
    paths = scan(manifest, folder / manifest.pdf_path, tmp / "scans" / sheet["sheet_id"], leave_blank=leave_blank)
    files = [("files", (p.name, p.read_bytes())) for p in paths]
    r = client.post(f"{API}/font-supplements/sheets/{sheet['sheet_id']}/scans", files=files, data={"ocr_check": "off"})
    assert r.status_code == 202, r.text
    return _wait(client, r.json()["task_id"])


def _layout(client: TestClient, doc_id: str, writer_id: str = "w1", **config: Any) -> dict[str, Any]:
    r = client.post(f"{API}/layouts", json={"doc_id": doc_id, "writer_id": writer_id, "config": config})
    _wait(client, r.json()["task_id"])
    return client.get(f"{API}/layouts/{r.json()['layout_id']}").json()


def _overview(client: TestClient) -> dict[str, Any]:
    return client.get(f"{API}/font-supplements").json()


def _missing(client: TestClient, layout: dict[str, Any], writer_id: str = "w1") -> dict[str, dict[str, Any]]:
    r = client.get(f"{API}/font-supplements/missing", params={"writer_id": writer_id, "layout_id": layout["layout_id"]})
    return {m["char"]: m for m in r.json()["missing"]}


def _error(resp: Any) -> tuple[int, str]:
    return resp.status_code, resp.json()["error"]["code"]


def test_missing_list_covers_formulas_tables_and_regions(client: TestClient) -> None:
    md = "永和中中国\n\n$$\\frac{x}{2}$$\n\n| 学 | 永 |\n| --- | --- |\n| 习 | 和 |\n"
    doc = client.post(f"{API}/documents/text", json={"title": "永", "text": md}).json()
    region = {"region_id": "r", "role": "field", "text": "工", "page_scope": "1", "x_mm": 30, "y_mm": 200,
              "width_mm": 60, "height_mm": 20}  # fmt: skip
    layout = _layout(client, doc["doc_id"], regions=[region])
    missing = _missing(client, layout)
    assert {"中", "国", "x", "2", "学", "习", "工"} == set(missing)  # and not the letters of \frac
    assert next(iter(missing)) == "中" and missing["中"]["count"] == 2
    assert missing["x"]["sources"] == ["formula"] and missing["学"]["sources"] == ["table"]
    assert missing["工"]["sources"] == ["region"]
    bad = {"writer_id": "w1", "layout_id": "none"}
    assert _error(client.get(f"{API}/font-supplements/missing", params=bad)) == (404, "LAYOUT_NOT_FOUND")


def test_missing_list_covers_vertical_layouts(client: TestClient) -> None:
    md = "永和“中”国，中\n\n$$\\frac{x}{2}$$\n\n| 学 | 永 |\n| --- | --- |\n| 习 | 和 |\n"
    doc = client.post(f"{API}/documents/text", json={"title": "永", "text": md}).json()
    region = {"region_id": "r", "role": "field", "text": "工", "page_scope": "1", "x_mm": 30, "y_mm": 200,
              "width_mm": 60, "height_mm": 20}  # fmt: skip
    layout = _layout(client, doc["doc_id"], text={"writing_direction": "vertical"}, regions=[region])
    missing = _missing(client, layout)
    assert set("中国x2学习工") <= set(missing)
    assert missing["中"]["count"] == 2
    # What it lists are characters of the text, not the shapes used in vertical writing
    assert set(missing) <= set(md + "工")


def test_a_past_job_can_be_rewritten_after_a_supplement(client: TestClient, tmp_path: Path) -> None:
    doc = client.post(f"{API}/documents/text", json={"title": "永", "text": "永和中"}).json()
    layout = _layout(client, doc["doc_id"])
    pages = f"{API}/layouts/{layout['layout_id']}/pages/0/paths?format=json"
    before = client.get(pages).json()
    client.post(f"{API}/machine/connect", json={"port": "mock"})
    job_id = client.post(f"{API}/jobs", json={"layout_id": layout["layout_id"]}).json()["job_id"]
    deadline = time.monotonic() + 60
    while client.get(f"{API}/jobs/{job_id}").json()["job_state"] != "COMPLETED":
        assert time.monotonic() < deadline
        time.sleep(0.05)
    assert client.get(f"{API}/jobs/{job_id}/rewrite").json()["source_changed"] is False

    _scan(client, tmp_path, _sheet(client, "中"))
    again = client.get(f"{API}/jobs/{job_id}/rewrite").json()
    assert (again["layout_id"], again["source_changed"]) == (layout["layout_id"], True)
    assert client.get(pages).json() == before


def test_supplement_retry_and_restore(client: TestClient, tmp_path: Path) -> None:
    font = tmp_path / "fonts" / "mine.hwfont"
    original, rows = font.read_bytes(), dump(font)
    doc = client.post(f"{API}/documents/text", json={"title": "永", "text": "永和中国学"}).json()
    first = _layout(client, doc["doc_id"])
    assert set(_missing(client, first)) == set("中国学")

    sheet = _sheet(client, "永中 国中学")
    assert sheet["chars"] == ["中", "国", "学"] and not sheet["creates_writer"]
    res = _scan(client, tmp_path, sheet, leave_blank="学")
    assert {c["char"]: c["status"] for c in res["chars"]} == {"中": "added", "国": "added", "学": "blank"}
    for table, old in rows.items():
        assert [r for r in dump(font)[table] if r in old] == old
    assert client.get(f"{API}/writers/active").json()["writer"]["writer_id"] == "w1"

    # The layout cache notices the new font
    second = _layout(client, doc["doc_id"])
    assert second["layout_id"] != first["layout_id"] and set(_missing(client, second)) == {"学"}
    assert {m["char"] for p in second["pages"] for m in p["missing_glyphs"]} == {"学"}

    # The same scan again: nothing new, so the font and its backup stay as they are
    merged = font.read_bytes()
    assert _overview(client)["sheets"][0]["remaining"] == ["学"]
    again = _scan(client, tmp_path, sheet, leave_blank="学")
    assert again["added"] == 0 and again["merge_id"] is None and font.read_bytes() == merged

    # Characters that failed go onto another sheet
    retry = _scan(client, tmp_path, _sheet(client, "学"))
    assert retry["added"] == 1 and _missing(client, _layout(client, doc["doc_id"])) == {}

    # Undo step by step: only the latest merge is offered
    undo = _overview(client)["restorable"]
    assert [m["merge_id"] for m in undo] == [retry["merge_id"]]
    restore = f"{API}/font-supplements/merges/{{}}/restore"
    assert _error(client.post(restore.format(res["merge_id"]))) == (409, "NOT_RESTORABLE")
    assert client.post(restore.format(retry["merge_id"])).json() == {"writer_id": "w1", "removed_writer": False}
    assert font.read_bytes() == merged
    assert client.post(restore.format(res["merge_id"])).status_code == 200
    assert font.read_bytes() == original and _overview(client)["restorable"] == []
    assert set(_missing(client, _layout(client, doc["doc_id"]))) == set("中国学")


def test_font_is_found_by_writer_id_not_by_name(tmp_path: Path) -> None:
    """Supplementing is no rebuild: no second writer appears, even next to a namesake."""
    fonts = tmp_path / "fonts"
    make_font(fonts / "mine.hwfont", "永和九年")
    make_font(fonts / "namesake.hwfont", "永和", writer_id="w2", version="9.0.0")
    # A file name that says nothing about the writer
    make_font(fonts / "zz_1.hwfont", "永和九年", writer_id="w3")
    files = {p.name: p.read_bytes() for p in fonts.glob("*.hwfont")}

    def glyph_counts(client: TestClient) -> dict[str, int]:
        return {w["writer_id"]: w["glyph_count"] for w in client.get(f"{API}/writers").json()["writers"]}

    with TestClient(create_app(_settings(tmp_path))) as client:
        before = glyph_counts(client)
        assert set(before) == {"w1", "w2", "w3"}
        result = _scan(client, tmp_path, _sheet(client, "中", writer_id="w3"))
        after = glyph_counts(client)

    assert (result["writer_id"], result["created_writer"], result["added"]) == ("w3", False, 1)
    assert after == {**before, "w3": before["w3"] + 1}
    now = {p.name: p.read_bytes() for p in fonts.glob("*.hwfont")}
    assert now.keys() == files.keys()
    assert [name for name in files if now[name] != files[name]] == ["zz_1.hwfont"]
    with HwFontReader(fonts / "zz_1.hwfont") as reader:
        assert (reader.meta.writer_id, reader.meta.writer_name) == ("w3", "张三")


def test_nothing_usable_leaves_the_font_alone(client: TestClient, tmp_path: Path) -> None:
    font = tmp_path / "fonts" / "mine.hwfont"
    before, stamp = font.read_bytes(), font.stat().st_mtime_ns
    res = _scan(client, tmp_path, _sheet(client, "中国"), leave_blank="中国")
    assert res["added"] == 0 and {c["status"] for c in res["chars"]} == {"blank"}
    assert font.read_bytes() == before and font.stat().st_mtime_ns == stamp
    assert _overview(client)["restorable"] == []


def test_sheet_survives_a_restart(tmp_path: Path) -> None:
    make_font(tmp_path / "fonts" / "mine.hwfont")
    with TestClient(create_app(_settings(tmp_path))) as c:
        sheet = _sheet(c, "中国", repeats=3)
        assert c.get(sheet["pdf_url"]).content.startswith(b"%PDF")
    with TestClient(create_app(_settings(tmp_path))) as c:
        found = _overview(c)["sheets"]
        assert found == [sheet] and sheet["created_at"] and sheet["repeats"] == 3
        merge = _scan(c, tmp_path, sheet)["merge_id"]
    with TestClient(create_app(_settings(tmp_path))) as c:
        assert [m["merge_id"] for m in _overview(c)["restorable"]] == [merge]


def test_demo_font_is_copied_not_changed(client: TestClient, tmp_path: Path) -> None:
    demo = tmp_path / "fonts" / "lin_kaishu.hwfont"
    before = demo.read_bytes()
    client.post(f"{API}/writers/active", json={"writer_id": DEMO})
    sheet = _sheet(client, "囧", writer_id=DEMO)
    assert sheet["creates_writer"] and sheet["target_writer_id"] is None
    res = _scan(client, tmp_path, sheet)
    assert res["created_writer"] and res["writer_id"] != DEMO and demo.read_bytes() == before
    active = client.get(f"{API}/writers/active").json()["writer"]
    assert active["writer_id"] == res["writer_id"] and active["writer_name"] == "林清河（补写）"
    assert active["glyph_count"] == 211

    # Later supplements of the demo font go into the same copy
    more = _sheet(client, "囧喆", writer_id=DEMO)
    assert more["chars"] == ["喆"] and more["target_writer_id"] == res["writer_id"]
    assert _scan(client, tmp_path, more)["writer_id"] == res["writer_id"]
    assert len(client.get(f"{API}/writers").json()["writers"]) == 3

    for expected in (False, True):
        merge_id = _overview(client)["restorable"][0]["merge_id"]
        undone = client.post(f"{API}/font-supplements/merges/{merge_id}/restore").json()
        assert undone["removed_writer"] is expected
    assert client.get(f"{API}/writers/active").json()["writer"]["writer_id"] == DEMO
    assert len(client.get(f"{API}/writers").json()["writers"]) == 2 and demo.read_bytes() == before


def test_a_font_replaced_since_cannot_be_restored(client: TestClient, tmp_path: Path) -> None:
    merge = _scan(client, tmp_path, _sheet(client, "中"))["merge_id"]
    path = tmp_path / "v2.hwfont"
    writer = HwFontWriter(path, HwFontMeta(writer_name="张三", writer_id="w1"))
    writer.add_variant("永", LINE)
    writer.finalize()
    client.post(f"{API}/writers", files={"file": ("mine.hwfont", path.read_bytes())})
    assert _overview(client)["restorable"] == []
    resp = client.post(f"{API}/font-supplements/merges/{merge}/restore")
    assert _error(resp) == (409, "NOT_RESTORABLE")
    with HwFontReader(tmp_path / "fonts" / "mine.hwfont") as reader:
        assert reader.charset() == {"永"}


def test_bad_requests(client: TestClient) -> None:
    def create(**body: Any) -> Any:
        return client.post(f"{API}/font-supplements/sheets", json={"writer_id": "w1", "chars": "中", **body})

    assert _error(create(writer_id="none")) == (404, "WRITER_NOT_FOUND")
    assert _error(create(chars=" 永")) == (422, "NO_CHARS")
    assert _error(create(chars="".join(chr(0x4E00 + i) for i in range(700)))) == (422, "TOO_MANY_CHARS")
    assert create(repeats=4).status_code == 422

    url = f"{API}/font-supplements/sheets/{_sheet(client, '中')['sheet_id']}/scans"
    one = [("files", ("a.png", b"x"))]
    assert _error(client.post(url, files=one * 2)) == (422, "INVALID_PAGES")
    assert _error(client.post(url, files=one, data={"pages": "1"})) == (422, "INVALID_PAGES")
    assert _error(client.post(f"{API}/font-supplements/sheets/sht_none/scans", files=one)) == (404, "SHEET_NOT_FOUND")

    busy = client.app.state.ctx.supplements.busy
    with busy:
        assert _error(client.post(url, files=one)) == (409, "SUPPLEMENT_BUSY")
        assert _error(client.post(f"{API}/font-supplements/merges/x/restore")) == (409, "SUPPLEMENT_BUSY")
    task = client.post(url, files=one).json()["task_id"]  # and it is free again afterwards
    assert {c["status"] for c in _wait(client, task)["chars"]} == {"page_unreadable"}
    client.post(f"{API}/writers/active", json={"writer_id": DEMO})
    client.delete(f"{API}/writers/w1")
    assert _error(client.post(url, files=one)) == (409, "WRITER_NOT_FOUND")
    assert not _overview(client)["sheets"][0]["writer_available"]


def test_supplement_while_a_job_waits_for_paper(client: TestClient, tmp_path: Path) -> None:
    doc = client.post(f"{API}/documents/text", json={"title": "永", "text": "永和中"}).json()
    region = {"region_id": "r", "role": "field", "text": "永", "page_scope": "2", "x_mm": 30, "y_mm": 30,
              "width_mm": 60, "height_mm": 20}  # fmt: skip
    layout = _layout(client, doc["doc_id"], regions=[region])
    paths = f"{API}/layouts/{layout['layout_id']}/pages/1/paths"
    page_two = client.get(paths).json()
    client.post(f"{API}/machine/connect", json={"port": "MOCK", "profile_id": "corexy_servo_a4", "mock": True})
    job = f"{API}/jobs/{client.post(f'{API}/jobs', json={'layout_id': layout['layout_id']}).json()['job_id']}"

    def until(state: str) -> None:
        deadline = time.monotonic() + 60
        while (now := client.get(job).json()["job_state"]) != state:
            assert time.monotonic() < deadline and now != "FAILED", now
            time.sleep(0.05)

    until("WAIT_PAPER")
    assert _scan(client, tmp_path, _sheet(client, "中"))["added"] == 1
    # The job goes on with the pages composed before; only the next layout uses the new font
    assert client.get(job).json()["job_state"] == "WAIT_PAPER" and client.get(paths).json() == page_two
    assert client.post(f"{job}/paper-ready", json={"page_index": 1}).status_code == 200
    until("COMPLETED")


def test_scan_pages_are_identified_whatever_the_order(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    uploads = tmp_path / "uploads"
    uploads.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(uploads))
    sheet = _sheet(client, "".join(chr(0x4E8C + i) for i in range(50)), repeats=3)
    assert sheet["page_count"] == 3
    folder = tmp_path / "data" / "font_builder" / "sheets" / sheet["sheet_id"]
    manifest = SheetManifest.load(folder / "manifest.json")
    scans = scan(manifest, folder / manifest.pdf_path, tmp_path / "scans")
    with Image.open(scans[1]) as img:
        hidden = img.convert("RGB")
    k = hidden.width / manifest.page_width_mm
    boxes = page_id_boxes_mm(manifest.page_width_mm)
    area = [(boxes[0][0] - 1) * k, (boxes[0][1] - 1) * k, (boxes[-1][2] + 1) * k, (boxes[-1][3] + 1) * k]
    ImageDraw.Draw(hidden).rectangle(area, fill="black")
    hidden.save(tmp_path / "hidden.png")

    url = f"{API}/font-supplements/sheets/{sheet['sheet_id']}/scan-pages"

    def identify(*paths: Path) -> Any:
        return client.post(url, files=[("files", (p.name, p.read_bytes())) for p in paths])

    broken = tmp_path / "broken.png"
    broken.write_text("not an image")
    before = sorted(p.name for p in folder.rglob("*"))
    assert identify(scans[2], scans[0], scans[1]).json() == {"pages": [2, 0, 1]}
    assert identify(scans[1], tmp_path / "hidden.png", broken, scans[1]).json() == {"pages": [1, None, None, 1]}
    assert _error(client.post(url.replace(sheet["sheet_id"], "none"), files=[("files", ("a.png", b"x"))])) == (
        404,
        "SHEET_NOT_FOUND",
    )
    monkeypatch.setattr(font_supplement, "MAX_SCAN_BYTES", 5)
    assert _error(identify(broken)) == (413, "FILE_TOO_LARGE")
    # Nothing is left behind, neither the uploads nor anything next to the sheet
    assert sorted(p.name for p in folder.rglob("*")) == before and list(uploads.iterdir()) == []
