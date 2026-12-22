"""What a whole-font build says about scans it could not use."""

from __future__ import annotations

from pathlib import Path
import time
from typing import Any

from fastapi.testclient import TestClient
from PIL import Image

from inkcraft.api.app import create_app
from inkcraft.config import Settings
from supplement_helpers import make_font, make_sheet, scan

ROOT = Path(__file__).resolve().parents[2]
API = "/api/v1"


def _build(client: TestClient, manifest: Path, scans: list[Path]) -> dict[str, Any]:
    files = [("files", (p.name, p.read_bytes())) for p in scans]
    data = {"writer_name": "测试", "engine": "local_cpu", "ocr_check": "off", "variants_per_char": "1",
            "target_preset": "scanned_only"}  # fmt: skip
    r = client.post(
        f"{API}/font-builder/build", files=[*files, ("manifest", ("m.json", manifest.read_bytes()))], data=data
    )
    assert r.status_code == 202, r.text
    deadline = time.monotonic() + 300
    while (task := client.get(f"{API}/tasks/{r.json()['task_id']}").json())["state"] not in ("done", "failed"):
        assert time.monotonic() < deadline, task
        time.sleep(0.5)
    return task


def test_unusable_scans_are_reported(tmp_path: Path) -> None:
    make_font(tmp_path / "fonts" / "mine.hwfont")
    sheet, pdf = make_sheet(tmp_path, "永中国", rows=1)
    manifest = tmp_path / "m.json"
    sheet.save(manifest)
    good = scan(sheet, pdf, tmp_path / "s")[0]
    cropped = tmp_path / "s" / "cropped.png"
    with Image.open(good) as img:
        w, h = img.size
        img.crop((w // 8, h // 10, w, h)).save(cropped)

    settings = Settings(root_dir=ROOT, fonts_dir=tmp_path / "fonts", data_dir=tmp_path / "data",
                        frontend_dist_dir=tmp_path / "none")  # fmt: skip
    with TestClient(create_app(settings)) as client:
        failed = _build(client, manifest, [cropped])
        assert failed["state"] == "failed" and "没有可用的扫描件" in failed["error"], failed
        assert "第 1 张" in failed["error"] and "定位标记" in failed["error"]
        assert len(client.get(f"{API}/writers").json()["writers"]) == 1

        done = _build(client, manifest, [good, cropped])
        assert done["state"] == "done", done
        assert len(done["result"]["skipped_scans"]) == 1 and "第 2 张" in done["result"]["skipped_scans"][0]
