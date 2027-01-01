"""Keep user-facing documentation in step with the code it describes."""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import re
from urllib.parse import unquote

import httpx2
import pytest

from inkcraft.mcp_server.tools import build_mcp_server

ROOT = Path(__file__).resolve().parents[2]
DOCS = [
    "README.md",
    "CHANGELOG.md",
    "CONTRIBUTING.md",
    "SECURITY.md",
    "docs/README.md",
    "docs/FEATURES.md",
    "docs/ai_writing.md",
    "docs/architecture.md",
    "docs/font_building.md",
    "docs/getting_started.md",
    "docs/machine_control.md",
    "docs/mcp.md",
    "docs/mineru.md",
    "docs/phone.md",
    "docs/troubleshooting.md",
    "docs/user_guide.md",
    "windows/README_WINDOWS.md",
]


def _english(doc: str) -> str:
    """Where the English version of a Chinese document lives."""
    return doc.replace("docs/", "docs/en/", 1) if doc.startswith("docs/") else doc.replace(".md", ".en.md")


# The changelog is kept in Chinese only
TRANSLATED = {doc: _english(doc) for doc in DOCS if doc != "CHANGELOG.md"}
ALL_DOCS = [*DOCS, *TRANSLATED.values()]


def _anchors(markdown: str) -> set[str]:
    """GitHub heading slugs."""
    text = re.sub(r"```.*?```", "", markdown, flags=re.S)
    headings = re.findall(r"^#+\s+(.+?)\s*$", text, flags=re.M)
    return {re.sub(r"[^\w\- ]", "", h.lower()).replace(" ", "-") for h in headings}


@pytest.mark.parametrize("doc", ALL_DOCS)
def test_relative_links_resolve(doc: str) -> None:
    path = ROOT / doc
    text = re.sub(r"```.*?```", "", path.read_text(encoding="utf-8"), flags=re.S)
    broken = []
    for target in re.findall(r"\]\(([^)\s]+)\)", text) + re.findall(r'\bsrc(?:set)?="([^"]+)"', text):
        if re.match(r"[a-z]+:", target):
            continue
        rel, _, anchor = unquote(target).partition("#")
        dest = (path.parent / rel).resolve() if rel else path
        if not dest.exists() or (anchor and anchor not in _anchors(dest.read_text(encoding="utf-8"))):
            broken.append(target)
    assert broken == []


def _structure(doc: str) -> dict[str, object]:
    """What a translation must keep: everything but the wording."""
    text = (ROOT / doc).read_text(encoding="utf-8")
    fences = re.findall(r"^\s*```(\w+)\n(.*?)^\s*```$", text, flags=re.M | re.S)
    body = re.sub(r"```.*?```", "", text, flags=re.S)
    return {
        "headings": [len(marks) for marks in re.findall(r"^(#+) ", body, flags=re.M)],
        "table rows": [row.count(" | ") for row in re.findall(r"^\s*\|.*\|$", body, flags=re.M)],
        "list items": re.findall(r"^( *(?:-|\d+\.)) ", body, flags=re.M),
        "images": [Path(src).name for src in re.findall(r'\bsrc(?:set)?="([^"]+)"', body)],
        "code blocks": [(lang, None if lang == "mermaid" else code) for lang, code in fences],
    }


@pytest.mark.parametrize(("doc", "english"), TRANSLATED.items())
def test_english_version_matches(doc: str, english: str) -> None:
    source, translation = _structure(doc), _structure(english)
    if doc == "docs/README.md":  # each index describes its own language's conventions
        rows = "table rows"
        assert len(source[rows]) == len(translation[rows])
    else:
        assert translation == source
    for own, other in ((doc, english), (english, doc)):
        target = os.path.relpath(ROOT / other, (ROOT / own).parent)
        assert f"]({target})" in (ROOT / own).read_text(encoding="utf-8").splitlines()[2]


def test_every_english_document_has_a_chinese_one() -> None:
    found = {p.relative_to(ROOT).as_posix() for p in (ROOT / "docs/en").glob("*.md")}
    found |= {p.relative_to(ROOT).as_posix() for d in (ROOT, ROOT / "windows") for p in d.glob("*.en.md")}
    assert found == set(TRANSLATED.values())


@pytest.mark.parametrize("folder", ["docs", "docs/en"])
def test_mcp_tools_are_documented(folder: str) -> None:
    server = build_mcp_server(httpx2.AsyncClient(), allow_local_files=True)
    section = (ROOT / folder / "mcp.md").read_text(encoding="utf-8").split("## 3.")[1].split("## 4.")[0]
    names = {tool.name for tool in asyncio.run(server.list_tools())}
    assert set(re.findall(r"`([a-z]+_[a-z_]+)`", section)) == names


@pytest.mark.parametrize("folder", ["docs", "docs/en"])
def test_builtin_profiles_are_documented(folder: str) -> None:
    profiles = json.loads((ROOT / "config/default_profiles.json").read_text(encoding="utf-8"))
    text = (ROOT / folder / "machine_control.md").read_text(encoding="utf-8")
    assert [p["profile_id"] for p in profiles if p["profile_id"] not in text] == []


def test_every_document_is_listed_and_checked() -> None:
    docs = {f"docs/{p.name}" for p in (ROOT / "docs").glob("*.md")}
    assert docs <= set(DOCS)
    for folder, listed in (("docs", DOCS), ("docs/en", [*TRANSLATED.values(), "CHANGELOG.md"])):
        index = (ROOT / folder / "README.md").read_text(encoding="utf-8")
        linked = {(ROOT / folder / target).resolve() for target in re.findall(r"\]\(([^)#\s]+)\)", index)}
        others = [doc for doc in listed if doc != f"{folder}/README.md"]
        assert [doc for doc in others if (ROOT / doc).resolve() not in linked] == []


@pytest.mark.parametrize("doc", ALL_DOCS)
def test_headings_and_code_blocks_are_well_formed(doc: str) -> None:
    text = (ROOT / doc).read_text(encoding="utf-8")
    fences = re.findall(r"^\s*```(.*)$", text, flags=re.M)
    assert len(fences) % 2 == 0
    assert all(fences[::2]), "code blocks need a language"
    body = re.sub(r"```.*?```", "", text, flags=re.S)
    levels = [len(marks) for marks in re.findall(r"^(#+) ", body, flags=re.M)]
    assert levels[0] == 1 and levels.count(1) == 1
    assert all(after - before <= 1 for before, after in zip(levels, levels[1:]))


@pytest.mark.parametrize("folder", ["docs", "docs/en"])
def test_launch_options_and_variables_are_documented(folder: str) -> None:
    text = (ROOT / folder / "getting_started.md").read_text(encoding="utf-8")
    entry = (ROOT / "backend/inkcraft/__main__.py").read_text(encoding="utf-8")
    config = (ROOT / "backend/inkcraft/config.py").read_text(encoding="utf-8")
    names = set(re.findall(r"add_argument\(\s*\"(--[a-z-]+)", entry))
    names |= set(re.findall(r"INKCRAFT_[A-Z_]+", entry + config))
    assert "--port" in names and "INKCRAFT_PORT" in names
    assert sorted(name for name in names if f"`{name}" not in text) == []


@pytest.mark.parametrize("folder", ["docs", "docs/en"])
def test_machine_endpoint_table_matches_openapi(folder: str) -> None:
    text = (ROOT / folder / "FEATURES.md").read_text(encoding="utf-8")
    section = text.split("## 2.")[1].split("## 3.")[0]
    rows = re.findall(r"^\| (?:GET|PUT|POST)[^|]*\|([^|]+)\|", section, flags=re.M)
    documented = {re.sub(r"\{\w+\}", "{}", p) for row in rows for p in re.findall(r"`(/[^`]+)`", row)}

    prefix = "/api/v1/machine"
    paths = json.loads((ROOT / "docs/openapi.json").read_text(encoding="utf-8"))["paths"]
    actual = {re.sub(r"\{\w+\}", "{}", p[len(prefix) :]) for p in paths if p.startswith(prefix)}
    assert documented == actual


@pytest.mark.parametrize("folder", ["docs", "docs/en"])
def test_other_routes_are_documented(folder: str) -> None:
    text = (ROOT / folder / "FEATURES.md").read_text(encoding="utf-8")
    section = text.split("## 2.")[1].split("## 3.")[0].split("\n### ")[1]
    rows = re.findall(r"^\| (`/[^|]+)\|", section, flags=re.M)
    documented = {group for row in rows for group in re.findall(r"`/([a-z-]+)`", row)}
    paths = json.loads((ROOT / "docs/openapi.json").read_text(encoding="utf-8"))["paths"]
    assert documented == {p.removeprefix("/api/v1/").split("/")[0] for p in paths} - {"machine"}
