"""``/usage`` tells a fresh installation from one in use, so that only new users see the guide."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
import shutil

from fastapi.testclient import TestClient
import pytest

from inkcraft.api.app import create_app
from inkcraft.config import Settings

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    # Only the samples: the fonts folder of a checkout may hold the developer's own writers
    fonts = tmp_path / "fonts"
    fonts.mkdir()
    for name in ("chen_xingshu", "lin_kaishu", "su_engineering"):
        shutil.copy(ROOT / "fonts" / f"{name}.hwfont", fonts)
    settings = Settings(
        root_dir=ROOT,
        fonts_dir=fonts,
        data_dir=tmp_path / "data",
        profiles_path=ROOT / "config" / "default_profiles.json",
        mcp_enabled=False,
    )
    with TestClient(create_app(settings)) as test_client:
        yield test_client


def _has_data(client: TestClient) -> bool:
    return client.get("/api/v1/usage").json()["has_data"]


def test_samples_that_ship_with_the_program_are_not_user_data(client: TestClient) -> None:
    assert client.get("/api/v1/writers").json()["writers"], "the sample writers should be there"
    assert client.get("/api/v1/documents/doc_demo").status_code == 200
    assert _has_data(client) is False


def test_a_document_is_user_data(client: TestClient) -> None:
    assert client.post("/api/v1/documents/text", json={"title": "信", "text": "你好"}).status_code < 300
    assert _has_data(client) is True


def test_a_layout_preset_is_user_data(client: TestClient) -> None:
    config = client.get("/api/v1/layout/defaults").json()["config"]
    preset = {"preset_id": "mine", "name": "我的", "description": "", "config": config}
    response = client.put("/api/v1/layout/presets/mine", json=preset)
    assert response.status_code == 200, response.text
    assert _has_data(client) is True
