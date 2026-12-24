"""Check every REST response the tests receive against the model documented in OpenAPI.

Routes do not validate their own responses (see ``inkcraft.api.responses``), and the frontend types
are generated from the documented models, so this is where a wrong description is caught.
"""

from __future__ import annotations

from functools import cache
import os
import re
from typing import Any

from fastapi.testclient import TestClient
import httpx
from pydantic import BaseModel
import pytest
from starlette.routing import compile_path

from inkcraft.api import responses
from inkcraft.api.app import create_app

# Tests must not ask GitHub for new versions.
os.environ["INKCRAFT_UPDATE_CHECK"] = "0"


@cache
def _documented_paths() -> list[tuple[re.Pattern[str], str, dict[str, Any]]]:
    """Every app has the same routes, and describing them takes most of a second."""
    paths = create_app().openapi()["paths"]
    return [(compile_path(template)[0], template, operations) for template, operations in paths.items()]


def _documented_model(response: httpx.Response) -> type[BaseModel]:
    if response.is_error:
        return responses.ApiErrorEnvelope
    method, path = response.request.method, response.request.url.path
    for pattern, template, operations in _documented_paths():
        if method.lower() in operations and pattern.match(path):
            documented = operations[method.lower()]["responses"][str(response.status_code)]
            schema = documented["content"]["application/json"]["schema"]
            assert "$ref" in schema, f"{method} {template} has no response model"
            return getattr(responses, schema["$ref"].rsplit("/", 1)[1])
    raise AssertionError(f"{method} {path} is not in the OpenAPI schema")


@pytest.fixture(autouse=True)
def _responses_match_openapi(monkeypatch: pytest.MonkeyPatch) -> None:
    send = TestClient.request

    def request(self: TestClient, *args: Any, **kwargs: Any) -> httpx.Response:
        response = send(self, *args, **kwargs)
        is_json = response.headers.get("content-type", "").startswith("application/json")
        if (
            is_json
            and response.request.url.path.startswith("/api/v1/")
            and "content-disposition" not in response.headers  # downloaded files
        ):
            model = _documented_model(response)
            model.model_validate_json(response.content, strict=True, extra="forbid")
        return response

    monkeypatch.setattr(TestClient, "request", request)
