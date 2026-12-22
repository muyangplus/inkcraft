"""Keep user-facing documentation in step with the code it describes."""

from __future__ import annotations

import json
from pathlib import Path
import re
from urllib.parse import unquote

import pytest

ROOT = Path(__file__).resolve().parents[2]
DOCS = [
    "README.md",
    "CONTRIBUTING.md",
    "SECURITY.md",
    "docs/README.md",
    "docs/FEATURES.md",
    "docs/machine_control.md",
    "windows/README_WINDOWS.md",
]


def _anchors(markdown: str) -> set[str]:
    """GitHub heading slugs."""
    text = re.sub(r"```.*?```", "", markdown, flags=re.S)
    headings = re.findall(r"^#+\s+(.+?)\s*$", text, flags=re.M)
    return {re.sub(r"[^\w\- ]", "", h.lower()).replace(" ", "-") for h in headings}


@pytest.mark.parametrize("doc", DOCS)
def test_relative_links_resolve(doc: str) -> None:
    path = ROOT / doc
    text = re.sub(r"```.*?```", "", path.read_text(encoding="utf-8"), flags=re.S)
    broken = []
    for target in re.findall(r"\]\(([^)\s]+)\)", text):
        if re.match(r"[a-z]+:", target):
            continue
        rel, _, anchor = unquote(target).partition("#")
        dest = (path.parent / rel).resolve() if rel else path
        if not dest.exists() or (anchor and anchor not in _anchors(dest.read_text(encoding="utf-8"))):
            broken.append(target)
    assert broken == []


def test_builtin_profiles_are_documented() -> None:
    profiles = json.loads((ROOT / "config/default_profiles.json").read_text(encoding="utf-8"))
    for doc in ("README.md", "docs/machine_control.md"):
        text = (ROOT / doc).read_text(encoding="utf-8")
        assert [p["profile_id"] for p in profiles if p["profile_id"] not in text] == []


def test_machine_endpoint_table_matches_openapi() -> None:
    text = (ROOT / "docs/FEATURES.md").read_text(encoding="utf-8")
    section = text.split("## 3.")[1].split("## 4.")[0]
    rows = re.findall(r"^\| (?:GET|PUT|POST)[^|]*\|([^|]+)\|", section, flags=re.M)
    documented = {re.sub(r"\{\w+\}", "{}", p) for row in rows for p in re.findall(r"`(/[^`]+)`", row)}

    prefix = "/api/v1/machine"
    paths = json.loads((ROOT / "docs/openapi.json").read_text(encoding="utf-8"))["paths"]
    actual = {re.sub(r"\{\w+\}", "{}", p[len(prefix) :]) for p in paths if p.startswith(prefix)}
    assert documented == actual
