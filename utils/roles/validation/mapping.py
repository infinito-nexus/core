from __future__ import annotations

from typing import TYPE_CHECKING

from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILES, ROLE_TYPE_ALL
from utils.roles.type import get_role_types

if TYPE_CHECKING:
    from pathlib import Path

FORBIDDEN_FILE = "Forbidden file(s) present"
MISSING_FILE = "Mandatory file(s) missing"
FORBIDDEN_ENTRY = "Forbidden entr(y|ies) present"
MISSING_ENTRY = "Mandatory entr(y|ies) missing"
KINDS = (FORBIDDEN_FILE, MISSING_FILE, FORBIDDEN_ENTRY, MISSING_ENTRY)


def _entry_for_type(file_entry: dict, role_type: str) -> dict | None:
    wildcard: dict | None = None
    for entry in file_entry.get("types") or []:
        if not isinstance(entry, dict):
            continue
        if entry.get("type") == role_type:
            return entry
        if entry.get("type") == ROLE_TYPE_ALL and wildcard is None:
            wildcard = entry
    return wildcard


def _allowed(entry: dict) -> bool:
    return "allowed" not in entry or bool(entry["allowed"])


def _merge_entries(entries: dict[str, dict[str, bool]], type_entry: dict) -> None:
    for sub in type_entry.get("entries") or []:
        path = sub.get("path") if isinstance(sub, dict) else None
        if not isinstance(path, str) or not path:
            continue
        slot = entries.setdefault(path, {"allowed": False, "mandatory": False})
        slot["allowed"] = slot["allowed"] or _allowed(sub)
        slot["mandatory"] = slot["mandatory"] or bool(sub.get("mandatory"))


def _aggregate_policy(
    file_entry: dict, role_types: frozenset[str]
) -> tuple[bool, bool, dict[str, dict[str, bool]]]:
    """
    Args:
        file_entry: a value of :data:`utils.roles.mapping.ROLE_FILES`.
        role_types: the types the role belongs to.

    Returns:
        ``(file_allowed, file_mandatory, entries)``: a concrete-type entry
        overrides the ``ROLE_TYPE_ALL`` wildcard, a type with neither forbids
        the file, and the policy is the union over *role_types*. *entries*
        maps each dotted path to ``{"allowed": bool, "mandatory": bool}``.
    """
    file_allowed = False
    file_mandatory = False
    entries: dict[str, dict[str, bool]] = {}
    for role_type in role_types:
        type_entry = _entry_for_type(file_entry, role_type)
        if type_entry is None:
            continue
        file_allowed = file_allowed or _allowed(type_entry)
        file_mandatory = file_mandatory or bool(type_entry.get("mandatory"))
        _merge_entries(entries, type_entry)
    return file_allowed, file_mandatory, entries


def _resolve_dotted(data: object, dotted: str) -> object:
    cursor: object = data
    for segment in dotted.split("."):
        if not isinstance(cursor, dict):
            return None
        cursor = cursor.get(segment)
    return cursor


def _value_present(value: object) -> bool:
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, (list, tuple, dict, set)):
        return bool(value)
    return True


def _entry_violations(
    path: Path, file_rel_path: str, rules: dict[str, dict[str, bool]]
) -> list[tuple[str, str]]:
    data = load_yaml_any(str(path), default_if_missing={})
    if not isinstance(data, dict):
        return []
    found: list[tuple[str, str]] = []
    for dotted, rule in sorted(rules.items()):
        has_value = _value_present(_resolve_dotted(data, dotted))
        if rule["mandatory"] and not has_value:
            found.append((MISSING_ENTRY, f"{file_rel_path}:{dotted}"))
        if not rule["allowed"] and has_value:
            found.append((FORBIDDEN_ENTRY, f"{file_rel_path}:{dotted}"))
    return found


def _file_violations(
    role_dir: Path, file_rel_path: str, role_types: frozenset[str]
) -> list[tuple[str, str]]:
    path = role_dir / file_rel_path
    present = path.is_file()
    allowed, mandatory, rules = _aggregate_policy(ROLE_FILES[file_rel_path], role_types)
    if not present:
        return [(MISSING_FILE, file_rel_path)] if mandatory else []
    found = [] if allowed else [(FORBIDDEN_FILE, file_rel_path)]
    return found + (_entry_violations(path, file_rel_path, rules) if rules else [])


def role_violations(role_dir: Path) -> list[tuple[str, str]]:
    """
    Args:
        role_dir: an absolute role directory.

    Returns:
        One ``(kind, location)`` pair per violation of the role-mapping
        SPOT, *kind* one of :data:`KINDS`, *location* the role-relative file
        or ``file:dotted`` entry; a value that is ``None``, blank or an empty
        collection counts as absent.
    """
    role_types = get_role_types(role_dir)
    return [
        violation
        for file_rel_path in ROLE_FILES
        for violation in _file_violations(role_dir, file_rel_path, role_types)
    ]
