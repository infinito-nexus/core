from __future__ import annotations

import re
from typing import TYPE_CHECKING

from utils.cache.files import read_text
from utils.roles.applications.wazuh.monitoring import WATCHER

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path

    from utils.roles.applications.wazuh.monitoring import RoleMonitoring

LOGGING_TEMPLATE = "roles/sys-svc-container/templates/logging.yml.j2"

_LOGGING = LOGGING_TEMPLATE.removeprefix("roles/")
_TEMPLATE_PATH = re.compile(r"[\w.-]{1,100}/templates/[\w./-]{1,200}\.j2")
_SUFFIXES = (".j2", ".yml", ".py")


def _named_templates(role_dir: Path) -> set[str]:
    named: set[str] = set()
    for path in role_dir.rglob("*"):
        if (
            path.suffix in _SUFFIXES
            and "tests" not in path.relative_to(role_dir).parts
            and path.is_file()
        ):
            named.update(_TEMPLATE_PATH.findall(read_text(str(path))))
    return named


def _uses_logging(role_dir: Path) -> bool:
    pending = _named_templates(role_dir)
    seen: set[str] = set()
    while pending:
        template = pending.pop()
        if template == _LOGGING:
            return True
        if template in seen:
            continue
        seen.add(template)
        source = role_dir.parent / template
        if source.is_file():
            pending.update(_TEMPLATE_PATH.findall(read_text(str(source))))
    return False


def uncollected_errors(roles_dir: Path, roles: Iterable[RoleMonitoring]) -> list[str]:
    """
    Args:
        roles_dir: the ``roles/`` directory of a checkout.
        roles: its roles as :func:`~utils.roles.applications.wazuh.monitoring.read_roles`
            returns them.

    Returns:
        One line per role whose files name :data:`LOGGING_TEMPLATE`, directly or
        through another template, while its lines are not collected.
        :data:`~utils.roles.applications.wazuh.monitoring.WATCHER` is left out.
    """
    return [
        f"{role.role}: names {LOGGING_TEMPLATE}, but is not among the collected apps"
        for role in roles
        if role.role != WATCHER
        and not role.collected
        and _uses_logging(roles_dir / role.role)
    ]
