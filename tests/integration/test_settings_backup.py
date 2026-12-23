"""Settings backup: what a file contains, how it is checked, and that an import is all or nothing."""

from __future__ import annotations

from collections.abc import Iterator
import json
from pathlib import Path
import time
from typing import Any

from fastapi.testclient import TestClient
import pytest

from inkcraft import __version__
from inkcraft.api.app import create_app
from inkcraft.api.schemas import MachineState
from inkcraft.config import Settings
from inkcraft.core.backup import MAX_BACKUP_BYTES
from inkcraft.grbl.controller import MachineController

ROOT = Path(__file__).resolve().parents[2]
SERVO = "corexy_servo_a4"
API = "/api/v1/settings/backup"


def _client(data_dir: Path) -> TestClient:
    return TestClient(
        create_app(
            Settings(
                root_dir=ROOT,
                fonts_dir=ROOT / "fonts",
                data_dir=data_dir,
                profiles_path=ROOT / "config" / "default_profiles.json",
                mock_speed_multiplier=20.0,
                mcp_enabled=False,
            )
        ),
        client=("127.0.0.1", 5000),  # the AI settings only answer this computer
    )


@pytest.fixture
def old(tmp_path: Path) -> Iterator[TestClient]:
    with _client(tmp_path / "old") as client:
        yield client


@pytest.fixture
def new(tmp_path: Path) -> Iterator[TestClient]:
    with _client(tmp_path / "new") as client:
        yield client


def _profiles(client: TestClient) -> dict[str, dict[str, Any]]:
    return {p["profile_id"]: p for p in client.get("/api/v1/machine/profiles").json()["profiles"]}


def _edit_profile(client: TestClient, profile_id: str = SERVO, **changes: Any) -> dict[str, Any]:
    profile = {**_profiles(client).get(profile_id, _profiles(client)[SERVO]), **changes}
    response = client.put(f"/api/v1/machine/profiles/{profile_id}", json=profile)
    assert response.status_code == 200, response.text
    return response.json()["profile"]


def _presets(client: TestClient) -> dict[str, dict[str, Any]]:
    listing = client.get("/api/v1/layout/presets?include_builtin=false").json()["presets"]
    return {p["preset_id"]: p for p in listing}


def _save_preset(client: TestClient, preset_id: str = "mine", **changes: Any) -> dict[str, Any]:
    config = client.get("/api/v1/layout/defaults").json()["config"]
    preset = {"preset_id": preset_id, "name": "周报", "description": "", "config": config, **changes}
    response = client.put(f"/api/v1/layout/presets/{preset_id}", json=preset)
    assert response.status_code == 200, response.text
    return response.json()["preset"]


def _template(client: TestClient, preset_id: str = "custom_a", name: str = "实验报告", size: float = 6.0) -> dict:
    config = client.get("/api/v1/layout/defaults").json()["config"]
    config["preset_id"] = preset_id
    config["text"]["font_size_mm"] = size
    return {
        "preset_id": preset_id,
        "name": name,
        "description": "A4",
        "created_at": "2026-12-01T00:00:00Z",
        "config": config,
    }


def _export(client: TestClient, templates: list[dict] = [], preferences: dict | None = None) -> dict[str, Any]:
    body = {"custom_presets": templates, "preferences": preferences or {}}
    response = client.post(f"{API}/export", json=body)
    assert response.status_code == 200, response.text
    return response.json()["backup"]


def _preview(client: TestClient, backup: Any, templates: list[dict] = []):
    content = backup if isinstance(backup, str) else json.dumps(backup, ensure_ascii=False)
    return client.post(f"{API}/preview", json={"content": content, "custom_presets": templates})


def _import(client: TestClient, backup: Any, templates: list[dict] = [], **body: Any):
    return client.post(
        f"{API}/import",
        json={"content": json.dumps(backup, ensure_ascii=False), "custom_presets": templates, **body},
    )


def _items(client: TestClient, backup: Any, templates: list[dict] = []) -> dict[str, dict[str, Any]]:
    response = _preview(client, backup, templates)
    assert response.status_code == 200, response.text
    return {i["key"]: i for i in response.json()["items"]}


def _servo(backup: dict[str, Any]) -> dict[str, Any]:
    return next(p for p in backup["machine_profiles"] if p["profile_id"] == SERVO)


def _without_port(profile: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in profile.items() if k != "port"}


# ---------------------------------------------------------------------------
# Round trip
# ---------------------------------------------------------------------------

def test_everything_arrives_on_a_new_computer(old: TestClient, new: TestClient) -> None:
    _edit_profile(old, feed_draw=1800.0, port="COM7", start_gcode="G4 P0.2")
    _edit_profile(old, "studio", name="工作室", port="/dev/ttyUSB3", macros=[{"name": "归位", "gcode": "G0 X0 Y0"}])
    _save_preset(old)
    template = _template(old)
    backup = _export(old, [template], {"theme": "dark"})

    preview = _preview(new, backup).json()
    status = {i["key"]: i["status"] for i in preview["items"]}
    assert status[f"profile:{SERVO}"] == "conflict"
    assert status["profile:studio"] == status["preset:mine"] == status["template:custom_a"] == "new"
    assert preview["preferences"] == {"theme": "dark"} and preview["blocked"] is None

    result = _import(new, backup, choices={f"profile:{SERVO}": "overwrite"})
    assert result.status_code == 200, result.text
    before, after = _profiles(old), _profiles(new)
    assert {k: _without_port(v) for k, v in after.items()} == {k: _without_port(v) for k, v in before.items()}
    assert _presets(new) == _presets(old)
    assert result.json()["custom_presets"] == [template]
    assert (result.json()["created"], result.json()["overwritten"]) == (3, 1)

    again = _items(new, backup, result.json()["custom_presets"])
    assert {i["status"] for i in again.values()} == {"same"}
    # Exporting the copy gives the same content
    copy = _export(new, result.json()["custom_presets"], {"theme": "dark"})
    ignored = ("created_at", "active_profile_id")
    assert {k: v for k, v in copy.items() if k not in ignored} == {
        k: v for k, v in backup.items() if k not in ignored
    }


def test_file_has_versions_but_nothing_of_this_computer(old: TestClient) -> None:
    _edit_profile(old, port="COM7")
    old.put("/api/v1/updates/settings", json={"proxy_mode": "proxy", "proxy_url": "http://10.0.0.9:7890"})
    old.post("/api/v1/documents/text", json={"title": "机密文稿", "text": "永和九年"})
    backup = _export(old)
    assert backup["format"] == "inkcraft-settings" and backup["format_version"] == 1
    assert backup["app_version"] == __version__
    text = json.dumps(backup, ensure_ascii=False)
    for private in ("COM7", "10.0.0.9", "机密文稿", str(ROOT)):
        assert private not in text


AI_KEY = "sk-test-NotARealKey-7f3a"


def _store_ai(client: TestClient, base_url: str, model: str, key: str) -> dict[str, bytes]:
    """Set up AI writing the way the workbench does; nothing is sent to the provider."""
    settings = {"protocol": "openai", "base_url": base_url, "model": model, "max_output_tokens": 4321}
    saved = client.put("/api/v1/ai/settings", json={**settings, "api_key": key})
    assert saved.status_code == 200 and saved.json()["has_key"] is True, saved.text
    consent = {"accepted": True, "request_url": saved.json()["request_url"]}
    assert client.put("/api/v1/ai/consent", json=consent).json()["ready"] is True
    files = _ai_files(client)
    assert set(files) == {"ai_key.json", "ai_settings.json"} and key.encode() in files["ai_key.json"]
    return files


def _ai_files(client: TestClient) -> dict[str, bytes]:
    data_dir = client.app.state.ctx.settings.DATA_DIR
    return {path.name: path.read_bytes() for path in data_dir.glob("ai_*")}


def test_key_and_settings_of_ai_writing_are_never_exported(old: TestClient) -> None:
    _store_ai(old, "https://ai.example.com/v1", "secret-model-9", AI_KEY)
    response = old.post(f"{API}/export", json={"custom_presets": [], "preferences": {"theme": "dark"}})
    assert response.status_code == 200, response.text
    text = response.text.lower()
    providers = [p["base_url"] for p in old.get("/api/v1/ai/settings").json()["presets"]]
    assert providers
    for private in (AI_KEY, "ai_key", "ai_settings", "api_key", "ai.example.com", "secret-model-9", *providers):
        assert private.lower() not in text
    for name in ("base_url", "request_url", "max_output_tokens", "confirmed_for", "4321"):
        assert name not in text


def test_names_filled_in_from_a_list_are_never_exported(old: TestClient) -> None:
    config = old.get("/api/v1/layout/defaults").json()["config"]
    region = {"region_id": "r1", "name": "称呼", "role": "field", "page_scope": "1"}
    config["regions"] = [{**region, "x_mm": 30, "y_mm": 40, "width_mm": 60, "height_mm": 12}]
    preset = {"preset_id": "form", "name": "请柬", "description": "", "config": config}
    assert old.put("/api/v1/layout/presets/form", json=preset).status_code == 200
    body = {
        "config": config,
        "source_name": "客户名单.xlsx",
        "columns": {"r1": "收件人"},
        "records": [{"row": 2, "label": "永和九", "texts": {"r1": "永和九年"}}],
    }
    created = old.post("/api/v1/layouts/batch", json=body)
    assert created.status_code == 202, created.text
    deadline = time.monotonic() + 60
    while (layout := old.get(f"/api/v1/layouts/{created.json()['layout_id']}")).status_code != 200:
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.05)
    assert "永和九年" in layout.text  # the list was stored with the layout

    text = json.dumps(_export(old), ensure_ascii=False)
    assert "请柬" in text and "称呼" in text  # the form itself is part of the backup
    for private in ("永和九", "客户名单", "收件人"):
        assert private not in text


def test_a_backup_cannot_change_ai_writing(new: TestClient) -> None:
    """Otherwise somebody's file could send the key of this computer to another address."""
    files = _store_ai(new, "https://ai.example.com/v1", "my-model", AI_KEY)
    status = new.get("/api/v1/ai/settings").json()
    foreign = {
        "protocol": "openai",
        "base_url": "https://evil.example.net/v1",
        "model": "evil",
        "max_output_tokens": 256,
        "confirmed_for": "openai https://evil.example.net/v1",
    }
    key = {"for": "openai https://evil.example.net/v1", "api_key": "sk-test-foreign"}
    backup = _export(new)
    backup |= {"ai_settings": foreign, "ai_key": key, "ai_settings.json": foreign, "ai_key.json": key, **foreign}
    backup["preferences"] = {"ai_settings": foreign, "ai_key": key}
    _servo(backup).update(feed_draw=1234.0, ai_settings=foreign, api_key="sk-test-foreign")

    preview = _preview(new, backup)
    assert preview.status_code == 200, preview.text
    assert {"ai_settings", "ai_key", "ai_key.json", "base_url"} <= set(preview.json()["ignored"])
    assert _ai_files(new) == files
    assert _import(new, backup, choices={f"profile:{SERVO}": "overwrite"}).status_code == 200
    assert _profiles(new)[SERVO]["feed_draw"] == 1234.0  # the import itself did happen
    assert _ai_files(new) == files
    assert new.get("/api/v1/ai/settings").json() == status
    assert "evil.example.net" not in json.dumps([_profiles(new), _export(new)])


def test_vertical_letter_paper_with_two_pens_survives_the_round_trip(old: TestClient, new: TestClient) -> None:
    presets = old.get("/api/v1/layout/presets").json()["presets"]
    letter = next(p for p in presets if p["preset_id"] == "letter_vertical")
    config = {**letter["config"], "preset_id": "my_letter"}
    assert config["text"]["writing_direction"] == "vertical" and config["text"]["ruled"]["pitch_mm"] == 12.0
    config["text"]["ruled"]["draw"] = True
    config["ink"] = {**config["ink"], "enabled": True, "heading_pen": "red"}
    mine = {**letter, "preset_id": "my_letter", "name": "我的信笺", "config": config}
    assert old.put("/api/v1/layout/presets/my_letter", json=mine).status_code == 200
    template = {"preset_id": "t1", "name": "竖排模板", "description": "", "created_at": "", "config": config}

    result = _import(new, _export(old, [template]))
    assert result.status_code == 200, result.text
    stored = new.get("/api/v1/layout/presets").json()["presets"]
    assert next(p for p in stored if p["preset_id"] == "my_letter")["config"] == config
    assert result.json()["custom_presets"] == [template]


def test_serial_port_of_this_computer_is_kept(old: TestClient, new: TestClient) -> None:
    _edit_profile(old, feed_draw=1500.0)
    _edit_profile(new, port="COM3")
    backup = _export(old)
    _servo(backup)["port"] = "COM9"  # edited by hand
    _edit_profile(old, "studio", name="工作室")

    changed = {c["field"] for c in _items(new, backup)[f"profile:{SERVO}"]["changes"]}
    assert changed == {"feed_draw"}
    assert _import(new, backup, choices={f"profile:{SERVO}": "overwrite"}).status_code == 200
    assert _profiles(new)[SERVO]["port"] == "COM3"
    assert _profiles(new)[SERVO]["feed_draw"] == 1500.0


def test_steps_for_undoing_a_calibration_stay_with_their_machine(old: TestClient, new: TestClient) -> None:
    """Undoing writes them to the firmware, where the steps of another machine would do harm."""
    _edit_profile(old, previous_steps={"$100": 111.0}, feed_draw=1500.0)
    _edit_profile(new, previous_steps={"$100": 80.0})
    _edit_profile(old, "studio", name="工作室", previous_steps={"$100": 111.0})
    backup = _export(old)
    assert all(p["previous_steps"] == {} for p in backup["machine_profiles"])

    for profile in backup["machine_profiles"]:
        profile["previous_steps"] = {"$100": 999.0}  # edited by hand
    choices = {f"profile:{SERVO}": "overwrite"}
    assert _import(new, backup, choices=choices).status_code == 200
    assert _profiles(new)[SERVO]["feed_draw"] == 1500.0
    assert _profiles(new)[SERVO]["previous_steps"] == {"$100": 80.0}
    assert _profiles(new)["studio"]["previous_steps"] == {}


def test_profile_in_use_is_only_taken_over_when_asked(old: TestClient, new: TestClient) -> None:
    old.app.state.ctx.db.set_active_profile("kx_grbl_laser")
    backup = _export(old)
    assert _preview(new, backup).json()["active_profile"]["key"] == "profile:kx_grbl_laser"

    def active() -> str:
        return new.get("/api/v1/machine/profiles").json()["active_profile_id"]

    before = active()
    assert _import(new, backup).status_code == 200 and active() == before != "kx_grbl_laser"
    assert _import(new, backup, use_active_profile=True).status_code == 200 and active() == "kx_grbl_laser"
    assert _preview(new, backup).json()["active_profile"] is None  # already in use


def _auto_clean(client: TestClient) -> bool:
    return client.get("/api/v1/storage/layouts").json()["auto_clean_layouts"]


def _switch_auto_clean(client: TestClient, enabled: bool) -> None:
    response = client.put("/api/v1/storage/settings", json={"auto_clean_layouts": enabled})
    assert response.status_code == 200, response.text


def test_cleanup_switch_is_only_taken_over_when_asked(old: TestClient, new: TestClient) -> None:
    _switch_auto_clean(old, False)
    backup = _export(old)
    assert backup["auto_clean_layouts"] is False
    assert _preview(new, backup).json()["auto_clean_layouts"] is False

    assert _import(new, backup).status_code == 200 and _auto_clean(new) is True
    assert _import(new, backup, use_auto_clean_layouts=True).status_code == 200 and _auto_clean(new) is False
    assert _preview(new, backup).json()["auto_clean_layouts"] is None  # the same here already


@pytest.mark.parametrize("enabled", [True, False])
def test_backup_from_before_the_cleanup_switch_leaves_it_alone(
    old: TestClient, new: TestClient, enabled: bool
) -> None:
    _switch_auto_clean(new, enabled)
    backup = _export(old)
    del backup["auto_clean_layouts"]
    preview = _preview(new, backup).json()
    assert preview["auto_clean_layouts"] is None and preview["ignored"] == []
    assert _import(new, backup, use_auto_clean_layouts=True).status_code == 200
    assert _auto_clean(new) is enabled


# ---------------------------------------------------------------------------
# Conflicts
# ---------------------------------------------------------------------------

def test_keeping_both_leaves_the_existing_ones_alone(old: TestClient, new: TestClient) -> None:
    _edit_profile(old, feed_draw=1800.0)
    _save_preset(old, description="旧电脑")
    backup = _export(old, [_template(old, size=8.0)])
    _save_preset(new, description="新电脑")
    mine = _template(new, size=6.0)
    before_profile, before_preset = _profiles(new)[SERVO], _presets(new)["mine"]

    choices = dict.fromkeys((f"profile:{SERVO}", "preset:mine", "template:custom_a"), "keep_both")
    result = _import(new, backup, [mine], choices=choices)
    assert result.status_code == 200, result.text
    assert _profiles(new)[SERVO] == before_profile and _presets(new)["mine"] == before_preset

    copy = _profiles(new)[f"{SERVO}_imported"]
    assert copy["feed_draw"] == 1800.0 and copy["name"] == f"{before_profile['name']}（导入）"
    assert _presets(new)["mine_imported"]["description"] == "旧电脑"
    kept, added = result.json()["custom_presets"]
    assert kept == mine
    assert added["name"] == "实验报告（导入）" and added["config"]["text"]["font_size_mm"] == 8.0
    assert added["config"]["preset_id"] == added["preset_id"] != "custom_a"

    # A second time gets another name instead of replacing the first copy
    _import(new, backup, result.json()["custom_presets"], choices=choices)
    assert f"{SERVO}_imported2" in _profiles(new)


def test_overwriting_and_skipping(old: TestClient, new: TestClient) -> None:
    _edit_profile(old, feed_draw=1800.0)
    backup = _export(old, [_template(old, size=8.0), _template(old, "custom_b", "信纸", size=9.0)])
    mine = [_template(new), _template(new, "custom_b", "信纸"), _template(new, "custom_c", "只在本机")]
    result = _import(
        new,
        backup,
        mine,
        choices={
            f"profile:{SERVO}": "skip",
            "template:custom_a": "overwrite",
            "template:custom_b": "skip",
        },
    ).json()
    assert _profiles(new)[SERVO]["feed_draw"] == 2400.0
    sizes = {t["preset_id"]: t["config"]["text"]["font_size_mm"] for t in result["custom_presets"]}
    assert sizes == {"custom_a": 8.0, "custom_b": 6.0, "custom_c": 6.0}
    assert (result["created"], result["overwritten"]) == (0, 1)


def test_same_name_under_another_id_is_a_conflict(old: TestClient, new: TestClient) -> None:
    backup = _export(old, [_template(old, "custom_old", size=8.0)])
    mine = _template(new, "custom_new")
    item = _items(new, backup, [mine])["template:custom_old"]
    assert item["status"] == "conflict" and item["existing_name"] == "实验报告"
    result = _import(new, backup, [mine], choices={"template:custom_old": "overwrite"}).json()
    (only,) = result["custom_presets"]
    assert only["preset_id"] == only["config"]["preset_id"] == "custom_new"
    assert only["config"]["text"]["font_size_mm"] == 8.0


def test_conflict_without_a_choice_changes_nothing(old: TestClient, new: TestClient) -> None:
    """The stored settings may have changed after the preview."""
    _edit_profile(old, feed_draw=1800.0)
    _edit_profile(old, "studio", name="工作室")
    before = _profiles(new)
    response = _import(new, _export(old))
    assert response.status_code == 422 and response.json()["error"]["code"] == "BACKUP_CHOICE_MISSING"
    assert _profiles(new) == before


def test_damaged_template_in_this_browser_does_not_block_an_import(old: TestClient, new: TestClient) -> None:
    broken = {"preset_id": "custom_x", "name": "坏模板", "config": {"text": {"font_size_mm": "?"}}}
    result = _import(new, _export(old, [_template(old)]), [broken])
    assert result.status_code == 200
    assert result.json()["custom_presets"][0] == broken and len(result.json()["custom_presets"]) == 2

    refused = new.post(f"{API}/export", json={"custom_presets": [broken]})
    assert refused.status_code == 422 and "坏模板" in refused.json()["error"]["message"]


# ---------------------------------------------------------------------------
# Files that cannot be used
# ---------------------------------------------------------------------------

def _broken_files(backup: dict[str, Any]) -> dict[str, tuple[str, str, str]]:
    def edited(**changes: Any) -> str:
        return json.dumps({**backup, **changes})

    def with_profile(**changes: Any) -> str:
        return edited(machine_profiles=[{**backup["machine_profiles"][0], **changes}])

    whole = json.dumps(backup)
    pen = backup["machine_profiles"][0]["pen"]
    first = backup["machine_profiles"][0]
    return {
        "empty": ("", "BACKUP_DAMAGED", "损坏"),
        "cut off": (whole[: len(whole) // 2], "BACKUP_DAMAGED", "损坏"),
        "too deep": ("[" * 200_000, "BACKUP_DAMAGED", "损坏"),
        "infinite": (whole.replace("2400.0", "1e999"), "BACKUP_DAMAGED", "损坏"),
        "not a number": (whole.replace("2400.0", "NaN"), "BACKUP_DAMAGED", "损坏"),
        "lone surrogate": (with_profile(name="\ud800"), "BACKUP_DAMAGED", "损坏"),
        "other json": ('{"name": "x"}', "BACKUP_WRONG_FILE", "不是墨迹工坊"),
        "list": ("[]", "BACKUP_WRONG_FILE", "不是墨迹工坊"),
        "no version": (edited(format_version=None), "BACKUP_DAMAGED", "版本号"),
        "too large": (whole + " " * MAX_BACKUP_BYTES, "BACKUP_TOO_LARGE", "过大"),
        "range": (with_profile(pen={**pen, "dwell_ms": 99999}), "BACKUP_INVALID", "pen.dwell_ms 超出允许范围"),
        "type": (with_profile(feed_draw="快"), "BACKUP_INVALID", "feed_draw 类型不对"),
        "option": (with_profile(origin="middle"), "BACKUP_INVALID", "origin 不是可用的选项"),
        "entry": (edited(machine_profiles=[7]), "BACKUP_INVALID", "第 1 项"),
        "twice": (edited(machine_profiles=[first, first]), "BACKUP_INVALID", "重复"),
        "path": (
            edited(layout_presets=[{"preset_id": "../x", "name": "x", "description": "", "config": {}}]),
            "BACKUP_INVALID",
            "标识",
        ),
    }


def test_unusable_files_are_explained_and_change_nothing(old: TestClient) -> None:
    before = _profiles(old)
    for case, (content, code, words) in _broken_files(_export(old)).items():
        for action in ("preview", "import"):
            response = old.post(f"{API}/{action}", json={"content": content})
            assert response.status_code == 422, case
            error = response.json()["error"]
            assert error["code"] == code and words in error["message"], (case, error)
    assert _profiles(old) == before


def test_newer_format_is_refused_with_the_reason(old: TestClient) -> None:
    backup = {**_export(old), "format_version": 2, "app_version": "9.1.0", "machine_profiles": "unknown shape"}
    error = _preview(old, backup).json()["error"]
    assert error["code"] == "BACKUP_TOO_NEW"
    assert "9.1.0" in error["message"] and "先更新" in error["message"]


def test_settings_this_version_does_not_know_are_listed(old: TestClient) -> None:
    backup = _export(old)
    backup["machine_profiles"][0]["pen"]["tilt_deg"] = 12
    assert _preview(old, backup).json()["ignored"] == ["machine_profiles.pen.tilt_deg"]


def test_preview_points_out_what_needs_a_look(old: TestClient, new: TestClient) -> None:
    _edit_profile(old, "studio", name="工作室", end_gcode="G0 Z9")
    template = _template(old)
    template["config"]["writer_mix"] = [{"writer_id": "nobody", "weight": 1.0}]
    template["config"]["page_rules"]["uniform"]["background_id"] = "bg_upload_1"
    items = _items(new, _export(old, [template]))
    assert "G-code" in items["profile:studio"]["notes"][0]
    assert len(items["template:custom_a"]["notes"]) == 2


# ---------------------------------------------------------------------------
# All or nothing
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("fails_at", ["database", "file"])
def test_failure_halfway_restores_everything(
    old: TestClient, new: TestClient, monkeypatch: pytest.MonkeyPatch, fails_at: str
) -> None:
    _edit_profile(old, feed_draw=1800.0)
    _edit_profile(old, "studio", name="工作室")
    _save_preset(old, "a", name="甲")
    _save_preset(old, "b", name="乙", description="旧电脑")
    _switch_auto_clean(old, False)
    backup = _export(old)
    _save_preset(new, "b", name="乙", description="新电脑")
    profiles, presets = _profiles(new), _presets(new)
    folder = new.app.state.ctx.presets.user_dir
    files = {p.name: p.read_bytes() for p in folder.iterdir()}

    if fails_at == "database":
        db = new.app.state.ctx.db
        write = db._write_profile

        def failing_write(profile: Any) -> None:
            if profile.profile_id == "studio":
                raise OSError("disk full")
            write(profile)

        monkeypatch.setattr(db, "_write_profile", failing_write)
    else:
        from inkcraft.core import presets as module

        write_file = module._write_atomic
        calls = []

        def failing_file(path: Path, content: bytes) -> None:
            calls.append(path)
            if len(calls) == 2:
                raise OSError("disk full")
            write_file(path, content)

        monkeypatch.setattr(module, "_write_atomic", failing_file)

    choices = {f"profile:{SERVO}": "overwrite", "preset:b": "overwrite"}
    response = _import(new, backup, choices=choices, use_auto_clean_layouts=True)
    assert response.status_code == 500 and response.json()["error"]["code"] == "BACKUP_IMPORT_FAILED"
    assert _profiles(new) == profiles and _presets(new) == presets
    assert {p.name: p.read_bytes() for p in folder.iterdir()} == files
    assert _auto_clean(new) is True
    assert new.app.state.ctx.layout_cleanup._load_enabled() is True  # after a restart as well

    monkeypatch.undo()
    assert _import(new, backup, choices=choices, use_auto_clean_layouts=True).status_code == 200
    assert _auto_clean(new) is False
    assert _presets(new)["b"]["description"] == "旧电脑"


# ---------------------------------------------------------------------------
# A machine at work
# ---------------------------------------------------------------------------

def _start_job(client: TestClient) -> str:
    doc = client.post("/api/v1/documents/text", json={"title": "长文", "text": "永和九年岁在癸丑" * 40}).json()
    created = client.post("/api/v1/layouts", json={"doc_id": doc["doc_id"]}).json()
    deadline = time.monotonic() + 20.0
    while client.get(f"/api/v1/tasks/{created['task_id']}").json()["state"] != "done":
        assert time.monotonic() < deadline
        time.sleep(0.05)
    job = client.post("/api/v1/jobs", json={"layout_id": created["layout_id"], "page_indices": [0]})
    assert job.status_code == 201, job.text
    return job.json()["job_id"]


def _connect_at_rest(client: TestClient) -> MachineController:
    """Connect the simulator, wait until its first pen lift is over, and stop the status polling.

    Importing is rightly refused while the pen still moves, which would hide what a test is about.
    The poll thread writes the reported state into the controller, so it must not run while a test
    sets states by hand.
    """
    connect = {"port": "MOCK", "profile_id": SERVO, "mock": True}
    assert client.post("/api/v1/machine/connect", json=connect).status_code == 200
    machine: MachineController = client.app.state.ctx.machine
    poller = machine._poll_thread
    assert poller is not None
    machine._stop_poll.set()
    machine._poll_wake.set()
    poller.join(timeout=10)
    assert not poller.is_alive()
    # Asks for the state anew: the one known so far may date from before the pen lift
    assert machine._wait_grbl_idle(timeout=20)
    assert machine.profile_change_blocked() is None and not machine._op_lock.locked()
    return machine


def test_import_is_refused_while_writing_or_paused(old: TestClient) -> None:
    backup = _export(old)
    _servo(backup)["feed_draw"] = 1234.0
    choices = {f"profile:{SERVO}": "overwrite"}
    connect = {"port": "MOCK", "profile_id": SERVO, "mock": True}
    assert old.post("/api/v1/machine/connect", json=connect).status_code == 200
    job_id = _start_job(old)

    def refused() -> None:
        assert "作业" in _preview(old, backup).json()["blocked"]
        response = _import(old, backup, choices=choices)
        assert response.status_code == 409 and response.json()["error"]["code"] == "INVALID_MACHINE_STATE"
        assert _profiles(old)[SERVO]["feed_draw"] == 2400.0

    refused()
    assert old.post(f"/api/v1/jobs/{job_id}/pause").status_code == 200
    refused()
    assert old.post("/api/v1/machine/estop").status_code == 200
    assert "急停" in _import(old, backup, choices=choices).json()["error"]["message"]


def test_only_a_machine_at_rest_accepts_an_import(old: TestClient) -> None:
    backup = _export(old)
    machine = _connect_at_rest(old)
    assert _import(old, backup).status_code == 200
    for state in MachineState:
        if state not in (MachineState.DISCONNECTED, MachineState.IDLE):
            machine._machine_state = state
            assert _import(old, backup).status_code == 409, state
            assert machine._machine_state == state  # nothing changed it meanwhile
    machine._machine_state = MachineState.IDLE
    assert _import(old, backup).status_code == 200


def test_import_does_not_wait_for_a_move_to_end(old: TestClient) -> None:
    backup = _export(old)
    with old.app.state.ctx.machine._op_lock:  # held while the pen travels
        assert _import(old, backup).status_code == 409


def test_import_never_talks_to_an_idle_machine(old: TestClient) -> None:
    backup = _export(old)
    _servo(backup)["feed_draw"] = 1234.0
    machine = _connect_at_rest(old)
    sent: list[str | bytes] = []
    machine.transport.send_line = sent.append
    machine.transport.send_realtime = sent.append

    assert _preview(old, backup).json()["active_profile"] is None
    result = _import(old, backup, choices={f"profile:{SERVO}": "overwrite"}, use_active_profile=True)
    assert result.status_code == 200, result.text
    assert sent == [] and machine.machine_state == MachineState.IDLE
    assert machine.profile.feed_draw == 1234.0  # as after editing the profile by hand


def test_failed_connection_does_not_block_an_import(old: TestClient) -> None:
    old.app.state.ctx.machine._machine_state = MachineState.ERROR
    assert _import(old, _export(old)).status_code == 200
