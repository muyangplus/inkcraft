"""Every JSON endpoint publishes a response model, and endpoints other tests skip match theirs."""

from __future__ import annotations

from pathlib import Path
import time

from fastapi.testclient import TestClient

from inkcraft.api.app import create_app
from inkcraft.config import Settings

ROOT = Path(__file__).resolve().parents[2]


def _app(tmp_path: Path):
    data_dir = tmp_path / "data"
    return create_app(
        Settings(
            root_dir=ROOT,
            fonts_dir=ROOT / "fonts",
            data_dir=data_dir,
            db_path=data_dir / "app.db",
            profiles_path=ROOT / "config" / "default_profiles.json",
        )
    )


def test_json_endpoints_have_response_models(tmp_path: Path) -> None:
    undocumented = [
        f"{method.upper()} {path}"
        for path, operations in _app(tmp_path).openapi()["paths"].items()
        for method, operation in operations.items()
        for status, response in operation["responses"].items()
        if status.startswith("2")
        and "additionalProperties" in response["content"].get("application/json", {}).get("schema", {})
        and "$ref" not in response["content"]["application/json"]["schema"]
    ]
    assert undocumented == []


def test_remaining_endpoints_match_their_models(tmp_path: Path) -> None:
    """The checks themselves run in ``tests/conftest.py`` on every response."""
    with TestClient(_app(tmp_path)) as client:
        assert client.get("/api/v1/machine/ports").status_code == 200
        config = client.get("/api/v1/layout/defaults").json()["config"]
        doc = client.post("/api/v1/documents/text", json={"title": "契约", "text": "永和九年"}).json()
        preview = client.post(
            "/api/v1/documents/preview", files={"file": ("a.txt", "永和九年".encode(), "text/plain")}
        ).json()
        assert client.delete(f"/api/v1/documents/preview/{preview['preview_id']}").status_code == 200

        created = client.post("/api/v1/layouts", json={"doc_id": doc["doc_id"], "config": config}).json()
        deadline = time.monotonic() + 20.0
        while client.get(f"/api/v1/tasks/{created['task_id']}").json()["state"] != "done":
            assert time.monotonic() < deadline
            time.sleep(0.05)
        layout = f"/api/v1/layouts/{created['layout_id']}"
        assert client.get(f"{layout}/pages/0/paths?format=json").json()["strokes"]

        client.post("/api/v1/machine/connect", json={"port": "MOCK", "mock": True})
        frame = client.post("/api/v1/machine/frame", json={"layout_id": created["layout_id"]})
        assert frame.status_code == 200, frame.text
        client.post("/api/v1/machine/estop")
