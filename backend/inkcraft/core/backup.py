"""Settings backup: one JSON file with machine profiles, layout presets, interface preferences and
the switch for cleaning up old layouts.

This module only decides; it writes nothing. ``plan_import`` compares a file with what is stored
now, and both the preview and the import use it, so what is shown is what happens.

Never part of a backup: documents, writers, jobs, uploaded backgrounds, serial ports, the steps from
before a size calibration, folders, the update settings (another repository or proxy must not be
switched on by opening a file), and the key and settings of AI writing (a file must neither carry the
key away nor point it at another address).
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
import math
from typing import Any, Literal

from pydantic import BaseModel, ValidationError

from inkcraft import __version__
from inkcraft.api.schemas import (
    BACKUP_FORMAT,
    BACKUP_FORMAT_VERSION,
    BrowserPreset,
    LayoutPreset,
    MachineProfile,
    SettingsBackup,
)
from inkcraft.core.presets import is_safe_preset_id

MAX_BACKUP_BYTES = 4 * 1024 * 1024
# What a profile holds without a computer and a machine of its own. The steps are written to the
# firmware when a size calibration is undone, so those of another machine must never arrive here.
_NOT_LOCAL: dict[str, Any] = {"port": "auto", "previous_steps": {}}
MAX_ID_LENGTH = 128
MAX_NAME_LENGTH = 200

ItemKind = Literal["profile", "preset", "template"]
Choice = Literal["overwrite", "keep_both", "skip"]
Entry = MachineProfile | LayoutPreset | BrowserPreset

_KIND_LABEL: dict[str, str] = {"profile": "机台档案", "preset": "版式预设", "template": "我的配置模板"}
_ID_FIELD: dict[str, str] = {"profile": "profile_id", "preset": "preset_id", "template": "preset_id"}
_SECTION_KIND: dict[str, ItemKind] = {
    "machine_profiles": "profile",
    "layout_presets": "preset",
    "custom_presets": "template",
}


class BackupError(ValueError):
    """The file cannot be used; the message is shown to the user."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


# ---------------------------------------------------------------------------
# Export
# ---------------------------------------------------------------------------

def build_backup(
    *,
    profiles: list[MachineProfile],
    active_profile_id: str | None,
    presets: list[LayoutPreset],
    templates: list[dict[str, Any]],
    preferences: dict[str, Any],
    auto_clean_layouts: bool,
) -> SettingsBackup:
    """Raises :class:`BackupError` rather than write a file that could not be imported again."""
    raw = {
        "format": BACKUP_FORMAT,
        "format_version": BACKUP_FORMAT_VERSION,
        "app_version": __version__,
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "active_profile_id": active_profile_id,
        "machine_profiles": [p.model_copy(update=_NOT_LOCAL).model_dump() for p in profiles],
        "layout_presets": [p.model_dump() for p in presets],
        "custom_presets": templates,
        "preferences": preferences,
        "auto_clean_layouts": auto_clean_layouts,
    }
    return parse_backup(json.dumps(raw, ensure_ascii=False, indent=2)).backup


# ---------------------------------------------------------------------------
# Reading a file
# ---------------------------------------------------------------------------

@dataclass
class ParsedBackup:
    backup: SettingsBackup
    # Settings written by a newer version that this one does not know
    ignored: list[str]


def _reject_constant(name: str) -> float:
    raise ValueError(f"非有限数值 {name}")


def _finite_float(text: str) -> float:
    value = float(text)
    if not math.isfinite(value):  # "1e999" parses as infinity
        raise ValueError(f"数值过大 {text}")
    return value


def parse_backup(content: str) -> ParsedBackup:
    try:
        size = len(content.encode("utf-8"))
    except UnicodeEncodeError:
        raise BackupError("BACKUP_DAMAGED", "备份文件已损坏：含有无法识别的字符") from None
    if size > MAX_BACKUP_BYTES:
        raise BackupError(
            "BACKUP_TOO_LARGE",
            f"文件过大（{size / 1024**2:.1f} MB），设置备份不会超过 {MAX_BACKUP_BYTES // 1024**2} MB，请确认选对了文件",
        )
    try:
        raw = json.loads(
            content.removeprefix("\ufeff"), parse_constant=_reject_constant, parse_float=_finite_float
        )
        # Escaped lone surrogates pass the parser but can be stored neither in the database nor in a file
        json.dumps(raw, ensure_ascii=False).encode("utf-8")
    except (ValueError, RecursionError):
        raise BackupError("BACKUP_DAMAGED", "备份文件已损坏或不完整，无法读取，请重新导出或换一份备份") from None

    if not isinstance(raw, dict) or raw.get("format") != BACKUP_FORMAT:
        raise BackupError("BACKUP_WRONG_FILE", "这不是墨迹工坊的设置备份文件")
    version = raw.get("format_version")
    if type(version) is not int or version < 1:
        raise BackupError("BACKUP_DAMAGED", "备份文件已损坏：缺少有效的格式版本号")
    if version > BACKUP_FORMAT_VERSION:
        made_by = raw.get("app_version")
        source = f"墨迹工坊 {made_by[:40]}" if isinstance(made_by, str) and made_by else "更新版本的墨迹工坊"
        raise BackupError(
            "BACKUP_TOO_NEW",
            f"这份备份由{source} 导出（格式版本 {version}），当前程序最高支持格式版本 {BACKUP_FORMAT_VERSION}。"
            "请先更新墨迹工坊再导入",
        )
    try:
        backup = SettingsBackup.model_validate(raw)
    except ValidationError as exc:
        raise BackupError("BACKUP_INVALID", _explain(exc, raw)) from None
    _check_entries(backup)
    return ParsedBackup(backup, sorted(set(_unknown_fields(raw, backup.model_dump()))))


def _explain(exc: ValidationError, raw: dict[str, Any]) -> str:
    """Name the first few bad fields in words the user can act on."""
    problems = []
    errors = exc.errors(include_url=False, include_context=False)
    for error in errors[:3]:
        loc = list(error["loc"])
        owner = ""
        if len(loc) >= 2 and loc[0] in _SECTION_KIND and isinstance(loc[1], int):
            entry = raw[loc[0]][loc[1]]
            name = entry.get("name") if isinstance(entry, dict) else None
            label = f"「{name[:40]}」" if isinstance(name, str) and name else f"第 {loc[1] + 1} 项"
            owner = f"{_KIND_LABEL[_SECTION_KIND[loc[0]]]}{label}的 "
            loc = loc[2:]
        kind = error["type"]
        if kind == "missing":
            reason = "缺失"
        elif kind.endswith(("_type", "_parsing", "_from_float")):
            reason = "类型不对"
        elif kind == "literal_error":
            reason = "不是可用的选项"
        elif kind.startswith(("greater_than", "less_than", "too_long", "too_short", "string_too")):
            reason = "超出允许范围"
        else:
            reason = "不合法"
        problems.append(f"{owner}{'.'.join(str(p) for p in loc) or '内容'} {reason}")
    more = f"，另有 {len(errors) - 3} 处问题" if len(errors) > 3 else ""
    return f"备份内容不合法：{'；'.join(problems)}{more}。没有导入任何内容"


def _sections(backup: SettingsBackup) -> Iterator[tuple[ItemKind, list[Any]]]:
    for section, kind in _SECTION_KIND.items():
        yield kind, getattr(backup, section)


def _check_entries(backup: SettingsBackup) -> None:
    for kind, entries in _sections(backup):
        label = _KIND_LABEL[kind]
        seen: set[str] = set()
        for entry in entries:
            entry_id = _id_of(kind, entry)
            usable = 0 < len(entry_id) <= MAX_ID_LENGTH and entry_id.isprintable() and "/" not in entry_id
            if kind == "preset":
                usable = is_safe_preset_id(entry_id)
            if not usable:
                raise BackupError("BACKUP_INVALID", f"备份内容不合法：{label}的标识 {entry_id[:40]!r} 不可用")
            if not entry.name.strip() or len(entry.name) > MAX_NAME_LENGTH:
                raise BackupError("BACKUP_INVALID", f"备份内容不合法：{label} {entry_id[:40]} 的名称为空或过长")
            if entry_id in seen:
                raise BackupError("BACKUP_INVALID", f"备份内容不合法：{label}中有重复的标识 {entry_id[:40]}")
            seen.add(entry_id)


def _unknown_fields(raw: Any, known: Any, path: str = "") -> Iterator[str]:
    if isinstance(raw, dict) and isinstance(known, dict):
        for key, value in raw.items():
            here = f"{path}.{key}" if path else str(key)
            if key in known:
                yield from _unknown_fields(value, known[key], here)
            else:
                yield here
    elif isinstance(raw, list) and isinstance(known, list):
        for a, b in zip(raw, known):
            yield from _unknown_fields(a, b, path)


# ---------------------------------------------------------------------------
# Comparing with what is stored
# ---------------------------------------------------------------------------

@dataclass
class PlanItem:
    key: str
    kind: ItemKind
    status: Literal["new", "same", "conflict"]
    # As in the file, but with the local values of a profile kept and, on a name match, the id stored here
    incoming: Entry
    existing_name: str | None = None
    changes: list[dict[str, Any]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


@dataclass
class ImportPlan:
    backup: SettingsBackup
    ignored: list[str]
    items: list[PlanItem]


@dataclass
class ImportResult:
    """What to store. Untouched entries are left out, except in ``templates``: the browser keeps
    its templates as one list, so it gets the whole new list back."""

    profiles: list[MachineProfile] = field(default_factory=list)
    presets: list[LayoutPreset] = field(default_factory=list)
    templates: list[dict[str, Any]] = field(default_factory=list)
    active_profile_id: str | None = None
    created: int = 0
    overwritten: int = 0
    skipped: int = 0


def _id_of(kind: ItemKind, entry: Entry) -> str:
    return getattr(entry, _ID_FIELD[kind])


def _with_id(kind: ItemKind, entry: Entry, entry_id: str) -> Entry:
    changes: dict[str, Any] = {_ID_FIELD[kind]: entry_id}
    if not isinstance(entry, MachineProfile) and entry.config.preset_id is not None:
        # The configuration names the preset it came from; that marks the active one in the list
        changes["config"] = entry.config.model_copy(update={"preset_id": entry_id})
    return entry.model_copy(update=changes)


def _flatten(value: Any, path: str = "") -> Iterator[tuple[str, Any]]:
    if isinstance(value, dict) and value:
        for key, child in value.items():
            yield from _flatten(child, f"{path}.{key}" if path else str(key))
    else:
        yield path, value


def _changes(before: BaseModel, after: BaseModel) -> list[dict[str, Any]]:
    # The creation time of a template says nothing about its content
    old = dict(_flatten(before.model_dump(mode="json", exclude={"created_at"})))
    new = dict(_flatten(after.model_dump(mode="json", exclude={"created_at"})))
    return [
        {"field": name, "before": old.get(name), "after": new.get(name)}
        for name in [*old, *(n for n in new if n not in old)]
        if old.get(name) != new.get(name)
    ]


def _references(value: Any, name: str) -> Iterator[str]:
    if isinstance(value, dict):
        for key, child in value.items():
            if key == name and isinstance(child, str) and child:
                yield child
            else:
                yield from _references(child, name)
    elif isinstance(value, list):
        for child in value:
            yield from _references(child, name)


def _notes(entry: Entry, writer_ids: set[str], background_ids: set[str]) -> list[str]:
    notes = []
    if isinstance(entry, MachineProfile):
        if entry.start_gcode.strip() or entry.end_gcode.strip():
            notes.append("含开始前或结束后自动发送的自定义 G-code，请在书写前核对")
        if entry.pen.mode == "servo" and entry.pen.servo_up.strip().upper() != "M5":
            notes.append("抬笔指令不是 M5，急停或复位时可能不会自动抬笔")
        return notes
    config = entry.config.model_dump()
    if not set(_references(config, "writer_id")) <= writer_ids:
        notes.append("用到的书写者不在这台电脑上，需另行导入笔迹字库")
    if not set(_references(config, "background_id")) <= background_ids:
        notes.append("用到的底稿图片不在这台电脑上，需重新上传")
    return notes


def _as_template(raw: dict[str, Any]) -> BrowserPreset | None:
    try:
        return BrowserPreset.model_validate(raw)
    except ValidationError:
        return None  # damaged in this browser; it can still be matched by id and name


def plan_import(
    parsed: ParsedBackup,
    *,
    profiles: list[MachineProfile],
    presets: list[LayoutPreset],
    templates: list[dict[str, Any]],
    writer_ids: set[str],
    background_ids: set[str],
) -> ImportPlan:
    current: dict[ItemKind, list[tuple[str, str, Entry | None]]] = {
        "profile": [(p.profile_id, p.name, p) for p in profiles],
        "preset": [(p.preset_id, p.name, p) for p in presets],
        "template": [
            (str(t.get("preset_id", "")), str(t.get("name", "")), _as_template(t)) for t in templates
        ],
    }
    items = []
    for kind, entries in _sections(parsed.backup):
        by_id = {entry_id: (name, entry) for entry_id, name, entry in current[kind]}
        # An entry matched by its id is not available for a match by name
        incoming_ids = {_id_of(kind, e) for e in entries}
        by_name = {name.strip(): entry_id for entry_id, name, _ in current[kind] if entry_id not in incoming_ids}
        for entry in entries:
            entry_id = _id_of(kind, entry)
            target = entry_id if entry_id in by_id else by_name.pop(entry.name.strip(), None)
            incoming = entry if target in (None, entry_id) else _with_id(kind, entry, target)
            existing_name, existing = by_id[target] if target is not None else (None, None)
            if isinstance(incoming, MachineProfile):
                local = {k: getattr(existing, k) for k in _NOT_LOCAL} if existing is not None else _NOT_LOCAL
                incoming = incoming.model_copy(update=local)
            changes = _changes(existing, incoming) if existing is not None else []
            items.append(
                PlanItem(
                    key=f"{kind}:{entry_id}",
                    kind=kind,
                    status="new" if target is None else "conflict" if changes or existing is None else "same",
                    incoming=incoming,
                    existing_name=existing_name,
                    changes=changes,
                    notes=_notes(incoming, writer_ids, background_ids),
                )
            )
    return ImportPlan(parsed.backup, parsed.ignored, items)


def _free(taken: set[str], candidates: Iterator[str]) -> str:
    result = next(c for c in candidates if c not in taken)
    taken.add(result)
    return result


def _numbered(first: str, pattern: str) -> Iterator[str]:
    yield first
    n = 2
    while True:
        yield pattern.format(n)
        n += 1


def resolve_import(
    plan: ImportPlan,
    choices: dict[str, Choice],
    *,
    profiles: list[MachineProfile],
    presets: list[LayoutPreset],
    templates: list[dict[str, Any]],
) -> ImportResult:
    """Apply the user's choices. Every conflict needs one: the stored settings may have changed
    since the preview, and then nothing may be overwritten unseen."""
    undecided = [i.incoming.name for i in plan.items if i.status == "conflict" and i.key not in choices]
    if undecided:
        raise BackupError(
            "BACKUP_CHOICE_MISSING", f"「{undecided[0]}」与现有内容冲突，但还没有选择如何处理，请重新选择备份文件"
        )
    result = ImportResult(templates=[dict(t) for t in templates])
    ids: dict[str, set[str]] = {
        "profile": {p.profile_id for p in profiles},
        "preset": {p.preset_id for p in presets},
        "template": {str(t.get("preset_id", "")) for t in templates},
    }
    names: dict[str, set[str]] = {
        "profile": {p.name for p in profiles},
        "preset": {p.name for p in presets},
        "template": {str(t.get("name", "")) for t in templates},
    }
    for item in plan.items:  # a copy must not take the id of another entry in the file
        ids[item.kind].add(_id_of(item.kind, item.incoming))

    for item in plan.items:
        choice = choices.get(item.key) if item.status == "conflict" else None
        entry = item.incoming
        entry_id = _id_of(item.kind, entry)
        if item.status == "same" or choice == "skip":
            result.skipped += 1
        else:
            if choice == "keep_both":
                base = entry_id[: MAX_ID_LENGTH // 2]
                entry_id = _free(ids[item.kind], _numbered(f"{base}_imported", f"{base}_imported{{}}"))
                stem = entry.name.replace("{", "{{").replace("}", "}}")
                name = _free(names[item.kind], _numbered(f"{entry.name}（导入）", f"{stem}（导入 {{}}）"))
                entry = _with_id(item.kind, entry, entry_id).model_copy(update={"name": name})
                if isinstance(entry, MachineProfile):
                    entry = entry.model_copy(update=_NOT_LOCAL)
            if choice == "overwrite":
                result.overwritten += 1
            else:
                result.created += 1
            if isinstance(entry, MachineProfile):
                result.profiles.append(entry)
            elif isinstance(entry, LayoutPreset):
                result.presets.append(entry)
            else:
                _put_template(result.templates, entry)
        if item.key == f"profile:{plan.backup.active_profile_id}":
            result.active_profile_id = entry_id
    return result


def _put_template(templates: list[dict[str, Any]], entry: BrowserPreset) -> None:
    dumped = entry.model_dump(mode="json")
    for i, old in enumerate(templates):
        if old.get("preset_id") == entry.preset_id:
            templates[i] = dumped
            return
    templates.append(dumped)
