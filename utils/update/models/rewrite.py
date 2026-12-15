from __future__ import annotations

import re
from typing import TYPE_CHECKING

from humanfriendly import parse_size

from plugins.filter.libretranslate_store import libretranslate_unselected
from utils.cache import hosts
from utils.cache.artefacts import checked, records, store_bytes, unpacked_bytes
from utils.roles.mapping import (
    ROLE_FILE_META_MODELS,
    ROLE_FILE_META_NETWORKS,
    ROLE_FILE_META_SERVICES,
)
from utils.storage.constrained import STORE_ROLE
from utils.update.pins import key_line

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping
    from pathlib import Path

    from utils.update.models.bump import Bump

STORE_SERVICE = "models"
FLOOR_KEY = "min_storage"
VALUE = re.compile(r'^(\s*[A-Za-z0-9_]+:[ \t]*)("?)([^"\s#]*)("?)(.*)$')
CHILD_STEP = 2


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _children(lines: list[str], start: int) -> tuple[int, int, int]:
    parent, end = _indent(lines[start]), start + 1
    while end < len(lines) and (not lines[end].strip() or _indent(lines[end]) > parent):
        end += 1
    while end > start + 1 and not lines[end - 1].strip():
        end -= 1
    child = min(
        (_indent(lines[at]) for at in range(start + 1, end) if lines[at].strip()),
        default=parent + CHILD_STEP,
    )
    return start + 1, end, child


def set_child(lines: list[str], start: int, key: str, value: str | None) -> None:
    """
    Args:
        lines: the lines of a YAML file, edited in place.
        start: the 0-based line of the mapping key whose child is set.
        key: the child key.
        value: its new value, kept in the quoting the old one used; None
            drops the key.
    """
    first, end, child = _children(lines, start)
    pattern = re.compile(rf"^ {{{child}}}{re.escape(key)}:")
    at = next((i for i in range(first, end) if pattern.match(lines[i])), None)
    if at is None:
        if value is not None:
            lines.insert(end, f"{' ' * child}{key}: {value}")
        return
    if value is None:
        del lines[at]
        return
    match = VALUE.match(lines[at])
    if match and (match[2] or match[3]):
        lines[at] = f"{match[1]}{match[2]}{value}{match[4]}{match[5]}"
    else:
        lines[at + 1] = f"{' ' * _indent(lines[at + 1])}{value}"


def _edit(path: Path, edits: Iterable[tuple[re.Pattern[str], Mapping]]) -> bool:
    text = path.read_text(encoding="utf-8")  # nocheck: cache-read rewritten below
    lines = text.splitlines()
    for pattern, values in edits:
        start = next((i for i, line in enumerate(lines) if pattern.match(line)), None)
        if start is None:
            raise ValueError(f"{path}: no line matches {pattern.pattern}")
        for key, value in values.items():
            set_child(lines, start, key, value)
    rewritten = "\n".join(lines) + "\n"
    if rewritten == text:
        return False
    path.write_text(rewritten, encoding="utf-8")
    return True


def apply(bumps: Iterable[Bump]) -> list[Path]:
    """
    Args:
        bumps: the bumps to write.

    Returns:
        Every manifest and networks file that changed.
    """
    changed = set()
    for bump in bumps:
        role = hosts.ROLES_DIR / bump.role
        manifest = [(re.compile(rf"^{re.escape(bump.key)}:"), bump.manifest)]
        if bump.manifest and _edit(role / ROLE_FILE_META_MODELS, manifest):
            changed.add(role / ROLE_FILE_META_MODELS)
        pinned = [
            (re.compile(rf"^\s+{re.escape(name)}:\s*$"), values)
            for name, values in bump.files.items()
        ]
        if pinned and _edit(role / ROLE_FILE_META_NETWORKS, pinned):
            changed.add(role / ROLE_FILE_META_NETWORKS)
    return sorted(changed)


def store_floor() -> int:
    """
    Returns:
        The bytes the svc-ai-models store needs, packed and unpacked, for
        every artefact it seeds: all but the Argos packages and MiniSBD
        models each LibreTranslate consumer selects itself.

    Raises:
        ValueError: an artefact breaks the manifest contract.
    """
    kept = {
        record["name"]
        for record in libretranslate_unselected(list(records("").values()))
    }
    seeded = [item for item in checked() if item.name in kept]
    return store_bytes(seeded) + unpacked_bytes(seeded)


def floor_update() -> Path | None:
    """
    Returns:
        The svc-ai-models services file when its store ``min_storage`` was
        rewritten to `store_floor`; None when it already matched.
    """
    path = hosts.ROLES_DIR / STORE_ROLE / ROLE_FILE_META_SERVICES
    if not path.is_file():
        return None
    text = path.read_text(encoding="utf-8")  # nocheck: cache-read rewritten below
    lines = text.splitlines()
    number = key_line(lines, STORE_SERVICE, FLOOR_KEY)
    match = VALUE.match(lines[number - 1]) if number else None
    if match is None:
        return None
    need = store_floor()
    if match[3] and parse_size(match[3]) == need:
        return None
    lines[number - 1] = f"{match[1]}{match[2]}{need}{match[4]}{match[5]}"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path
