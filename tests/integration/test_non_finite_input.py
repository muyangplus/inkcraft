"""JSON written by Python may hold NaN and Infinity; they must be refused, not stored."""

import pytest
from fastapi.testclient import TestClient

from inkcraft.api.app import create_app
from inkcraft.config import Settings

HEADERS = {"Content-Type": "application/json"}


@pytest.fixture
def client(tmp_path):
    settings = Settings(data_dir=tmp_path / "data", fonts_dir=tmp_path / "fonts")
    with TestClient(create_app(settings), raise_server_exceptions=False) as c:
        yield c


def test_a_rejected_nan_is_reported_as_invalid_input(client):
    res = client.post("/api/v1/machine/pen", content='{"state": NaN}', headers=HEADERS)
    assert res.status_code == 422
    assert res.json()["error"]["code"] == "VALIDATION_ERROR"


@pytest.mark.parametrize("body", ['{"feed_draw": NaN}', '{"workspace_mm": {"x": Infinity, "y": 310}}'])
def test_a_machine_profile_with_a_non_finite_number_is_not_saved(client, body):
    before = client.get("/api/v1/machine/profiles").json()
    res = client.put("/api/v1/machine/profiles/mine", content=body, headers=HEADERS)
    after = client.get("/api/v1/machine/profiles")
    assert (res.status_code, after.status_code) == (422, 200)
    assert after.json() == before
