from __future__ import annotations

import re
from typing import TYPE_CHECKING

from utils.annotations.suppress import line_has_rule
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.entity.name import entity_name
from utils.roles.guide import GUIDE_SERVICE_KEY
from utils.roles.mapping import ROLE_FILE_META_SERVICES

if TYPE_CHECKING:
    from pathlib import Path

GATE = re.compile(r"'([a-z0-9-]+)' in group_names")
PLAYWRIGHT_FLAG_RULE = "playwright-service-flag"
OUTSIDE_CONTRACT = frozenset({GUIDE_SERVICE_KEY, "semaphore"})


def load_services(role_dir: Path) -> dict:
    """Args:
        role_dir: the role directory.

    Returns:
        The parsed ``meta/services.yml``, ``{}`` when the role ships none.
    """
    path = role_dir / ROLE_FILE_META_SERVICES
    if not path.is_file():
        return {}
    loaded = load_yaml_any(str(path))
    return loaded if isinstance(loaded, dict) else {}


def suppressed_keys(role_dir: Path, rule: str) -> set[str]:
    """Args:
        role_dir: the role directory.
        rule: the nocheck rule to look for.

    Returns:
        The top-level keys of ``meta/services.yml`` whose comment block
        directly above carries ``# nocheck: <rule>``; a blank line breaks the
        block.
    """
    path = role_dir / ROLE_FILE_META_SERVICES
    if not path.is_file():
        return set()
    keys: set[str] = set()
    pending = False
    for raw in read_text(str(path)).splitlines():
        stripped = raw.strip()
        if stripped.startswith("#"):
            pending = pending or line_has_rule(raw, rule)
            continue
        if pending and stripped and not raw.startswith((" ", "\t")):
            keys.add(stripped.split(":", 1)[0].strip())
        pending = False
    return keys


def gate_peer(entry: object) -> str | None:
    """Args:
        entry: one top-level entry of ``meta/services.yml``.

    Returns:
        The role id its ``enabled`` flag gates on through
        ``'<role>' in group_names``, ``None`` when it gates on none.
    """
    if not isinstance(entry, dict):
        return None
    match = GATE.search(str(entry.get("enabled", "")))
    return match.group(1) if match else None


def integrations(role_dir: Path, roles_dir: Path) -> list[tuple[str, str]]:
    """Args:
        role_dir: the role directory.
        roles_dir: the directory holding every role.

    Returns:
        ``(service key, peer role)`` for every top-level entry gated on another
        role of the tree, sorted, leaving out the entries marked
        ``# nocheck: playwright-service-flag`` (no Playwright surface) and the
        keys in :data:`OUTSIDE_CONTRACT`: the guide key states a documentation
        replay and the semaphore key a controller acting from outside the
        role, neither an integration of the role's own contract.
    """
    role = role_dir.name
    primary = entity_name(role) or role
    skipped = suppressed_keys(role_dir, PLAYWRIGHT_FLAG_RULE)
    found = []
    for key, entry in load_services(role_dir).items():
        peer = gate_peer(entry)
        if (
            key == primary
            or key in skipped
            or key in OUTSIDE_CONTRACT
            or peer in (None, role)
            or not (roles_dir / str(peer)).is_dir()
        ):
            continue
        found.append((str(key), str(peer)))
    return sorted(found)
