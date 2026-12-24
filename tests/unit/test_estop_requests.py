"""Esc stops the machine while a request that moves it is under way, so the page must know them all."""

from __future__ import annotations

import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]

# These move nothing, report the move themselves before they answer (jogging), or only lift the pen (connect).
NOT_MOVING = {
    "/api/v1/machine/profiles/{profile_id}",
    "/api/v1/machine/connect",
    "/api/v1/machine/disconnect",
    "/api/v1/machine/jog",
    "/api/v1/machine/jog/cancel",
    "/api/v1/machine/estop",
    "/api/v1/machine/grbl-settings",
    "/api/v1/machine/alignment",
    "/api/v1/machine/alignment/confirm",
    "/api/v1/machine/calibration/size/preview",
    "/api/v1/machine/calibration/size/apply",
    "/api/v1/machine/calibration/size/restore",
    "/api/v1/machine/calibration/pen/apply",
    "/api/v1/machine/calibration/nib/offsets",
    "/api/v1/machine/calibration/brush/apply",
    "/api/v1/queue",
    "/api/v1/queue/order",
    "/api/v1/queue/done",
    "/api/v1/queue/{item_id}",
    "/api/v1/queue/{item_id}/again",
}


def test_every_request_that_moves_the_machine_is_listed():
    source = (ROOT / "frontend/src/api/restClient.ts").read_text(encoding="utf-8")
    block = re.search(r"MOVING_REQUESTS = new Set<string>\(\[(.*?)\]\)", source, re.S)
    assert block
    listed = set(re.findall(r"'(/api/v1/[^']+)'", block[1]))
    paths = json.loads((ROOT / "docs/openapi.json").read_text(encoding="utf-8"))["paths"]
    changing = {
        path
        for path, methods in paths.items()
        if path.startswith(("/api/v1/machine/", "/api/v1/jobs", "/api/v1/queue")) and set(methods) - {"get", "parameters"}
    }
    assert not listed & NOT_MOVING
    assert changing == listed | NOT_MOVING, "说明新接口会不会移动写字机：加入 MOVING_REQUESTS 或 NOT_MOVING"
