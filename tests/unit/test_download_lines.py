"""The shared examples that every program reading the list of download lines has to agree with."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from inkcraft.update import lines
from inkcraft.update.line_list import BUILT_IN

CASES: dict[str, list[Any]] = json.loads(Path(__file__).with_name("lines_cases.json").read_text(encoding="utf-8"))
FOUND = [{"id": i} for i in ("site", "github", "github/a.example.cn")]


def _list(version: int = 1, **more: object) -> str:
    return json.dumps({"schema": 1, "version": version, "sources": [], **more})


@pytest.mark.parametrize("case", CASES["ways"], ids=lambda c: c["说明"])
def test_ways(case: dict[str, Any]) -> None:
    found = lines.ways(lines.read(json.dumps(case["list"])), case["urls"])
    assert [{"id": w["id"], "url": w["url"]} for w in found] == case["ways"]


@pytest.mark.parametrize("case", CASES["choose"])
def test_choose(case: dict[str, Any]) -> None:
    if case["ids"] is None:
        with pytest.raises(LookupError):
            lines.choose(FOUND, case["source"], case["mirror"])
    else:
        assert [w["id"] for w in lines.choose(FOUND, case["source"], case["mirror"])] == case["ids"]


@pytest.mark.parametrize("bad", CASES["refuse"])
def test_refused_lists(bad: object) -> None:
    with pytest.raises(ValueError):
        lines.read(json.dumps(bad))


@pytest.mark.parametrize("case", CASES["probe"])
def test_probe_limits(case: dict[str, Any]) -> None:
    probe = lines.read(_list(probe=case["told"]))["probe"]
    assert probe.items() >= {k: v for k, v in case.items() if k != "told"}.items()


@pytest.mark.parametrize("case", CASES["best"], ids=lambda c: c["说明"])
def test_best_list(case: dict[str, Any]) -> None:
    texts = [None if case[k] is None else _list(case[k]) for k in ("fetched", "saved", "built_in")]
    assert lines.best(*texts)["version"] == case["version"]


@pytest.mark.parametrize("case", CASES["order"], ids=lambda c: c["说明"])
def test_order(case: dict[str, Any]) -> None:
    assert [w["id"] for w in lines.order(FOUND, case["speeds"])] == case["order"]


def test_built_in_list_covers_updates() -> None:
    sources = {s["id"]: s for s in lines.read(BUILT_IN.read_text(encoding="utf-8"))["sources"]}
    assert "https://www.muyangplus.top/dl/" in sources["site"]["bases"].values()
    assert "release" in sources["github"]["bases"]
