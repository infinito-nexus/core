from __future__ import annotations

import re
from typing import TYPE_CHECKING

from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_DOMAINS

if TYPE_CHECKING:
    from pathlib import Path

_PLACEHOLDER_RE = re.compile(r"\{\{\s*([A-Za-z_][A-Za-z0-9_]*)\s*\}\}")


def substituted(text: str, context: dict) -> str | None:
    """Args:
        text: Text carrying plain variable placeholders (``{{ NAME }}``).
        context: Values by variable name.

    Returns:
        The text with every placeholder replaced, or ``None`` when a
        placeholder names a missing variable or the text holds other Jinja.
    """
    missing = False

    def replace(match: re.Match) -> str:
        nonlocal missing
        if match.group(1) not in context:
            missing = True
            return match.group(0)
        return str(context[match.group(1)])

    result = _PLACEHOLDER_RE.sub(replace, text)
    return None if missing or "{" in result else result


def canonical_domain(roles_dir: Path, application_id: str, primary: str) -> str | None:
    """Args:
        roles_dir: Directory holding the roles.
        application_id: Role name.
        primary: Value of ``DOMAIN_PRIMARY``.

    Returns:
        The role's first canonical domain rendered for *primary*, ``None`` when
        the role declares none or its template needs more than
        ``DOMAIN_PRIMARY``.
    """
    path = roles_dir / application_id / ROLE_FILE_META_DOMAINS
    canonical = (
        (load_yaml_any(str(path)) or {}).get("canonical") if path.is_file() else None
    )
    while isinstance(canonical, (dict, list)) and canonical:
        canonical = (
            next(iter(canonical.values()))
            if isinstance(canonical, dict)
            else canonical[0]
        )
    if not canonical:
        return None
    return substituted(str(canonical), {"DOMAIN_PRIMARY": primary})
