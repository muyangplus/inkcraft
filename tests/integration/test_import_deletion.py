"""A document deleted while it is still being parsed stays deleted."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path
import threading
import time
from typing import Any

from fastapi.testclient import TestClient
import pytest

from inkcraft.api.app import create_app
from inkcraft.config import Settings
from inkcraft.docparse import service

API = "/api/v1"


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    with TestClient(create_app(Settings(data_dir=tmp_path / "data", fonts_dir=tmp_path / "fonts"))) as c:
        yield c


class _SlowParser:
    """Parses for real, but only after it has been let through."""

    def __init__(self, fails: bool) -> None:
        self.fails = fails
        self.parse: Callable[..., Any] = service.parse_document
        self.running = threading.Event()
        self.release = threading.Event()

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        self.running.set()
        assert self.release.wait(20)
        if self.fails:
            raise ValueError("读不懂")
        return self.parse(*args, **kwargs)


def _upload(client: TestClient) -> tuple[str, str]:
    body = client.post(f"{API}/documents", files={"file": ("信.txt", "正文".encode())}).json()
    return body["doc_id"], body["task_id"]


def _ended(client: TestClient, task_id: str) -> dict[str, Any]:
    for _ in range(1000):
        task = client.get(f"{API}/tasks/{task_id}").json()
        if task["state"] in ("done", "failed"):
            return task
        time.sleep(0.01)
    raise AssertionError("timed out")


@pytest.mark.parametrize("fails", [False, True], ids=["parsed", "unreadable"])
def test_deleting_during_parsing(client: TestClient, monkeypatch: pytest.MonkeyPatch, fails: bool) -> None:
    parser = _SlowParser(fails)
    monkeypatch.setattr(service, "parse_document", parser)
    doc_id, task_id = _upload(client)
    assert parser.running.wait(5)
    assert client.delete(f"{API}/documents/{doc_id}").status_code == 200
    parser.release.set()

    assert _ended(client, task_id)["state"] == "failed"
    assert doc_id not in [d["doc_id"] for d in client.get(f"{API}/documents").json()["documents"]]
    assert not client.app.state.ctx.doc_dir(doc_id).exists()


def test_renaming_during_parsing(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    parser = _SlowParser(False)
    monkeypatch.setattr(service, "parse_document", parser)
    doc_id, task_id = _upload(client)
    assert parser.running.wait(5)
    client.patch(f"{API}/documents/{doc_id}", json={"filename": "给外婆的信"})
    parser.release.set()
    assert _ended(client, task_id)["state"] == "done"
    assert client.get(f"{API}/documents/{doc_id}").json()["source"]["filename"] == "给外婆的信"


def test_split_import_goes_on_without_the_deleted_part(client: TestClient) -> None:
    from inkcraft.docparse.preview import commit_preview_projects, load_preview_manifest

    ctx = client.app.state.ctx
    text = "# 一\n\n甲\n\n# 二\n\n乙".encode()
    preview = client.post(f"{API}/documents/preview", files={"file": ("a.md", text)}).json()
    pdir, manifest = load_preview_manifest(ctx.settings.cache_dir / "previews", preview["preview_id"])
    from inkcraft.api.schemas import CommitImportProjectSpec

    specs = [CommitImportProjectSpec(title=t, page_indices=[0]) for t in ("甲", "乙")]
    created, run = commit_preview_projects(pdir=pdir, manifest=manifest, projects=specs, mode_hint="reflow", ctx=ctx)
    gone, kept = (d["doc_id"] for d in created)
    client.delete(f"{API}/documents/{gone}")
    result = run("task", lambda *_: None)
    assert [d["doc_id"] for d in result["documents"]] == [kept]
    assert client.get(f"{API}/documents/{gone}").status_code == 404


def test_an_id_of_dots_never_names_the_whole_folder(client: TestClient) -> None:
    doc = client.post(f"{API}/documents/text", json={"title": "信", "text": "正文"}).json()
    # Sent as it is: a client would normally resolve "." before sending
    assert client.delete(f"{API}/documents/%2E").status_code == 400
    assert client.get(f"{API}/documents/{doc['doc_id']}/blocks").status_code == 200


def test_a_crash_while_saving_keeps_the_manuscript(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from inkcraft.core import files

    doc = client.post(f"{API}/documents/text", json={"title": "信", "text": "正文"}).json()
    url = f"{API}/documents/{doc['doc_id']}/markdown"
    before = client.get(url).json()

    replace = files.os.replace

    def crash(src: Path, dst: Path) -> None:
        if Path(dst).name == "docir.json":
            raise OSError("power cut")
        replace(src, dst)

    monkeypatch.setattr(files.os, "replace", crash)
    with pytest.raises(OSError, match="power cut"):
        client.put(url, json={"markdown": "新的"})
    assert client.get(url).json() == before
