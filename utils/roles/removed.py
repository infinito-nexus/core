"""Roles that left the repository, and the message for a server that still names one.

Without it, an inventory of an older release fails with a list of unknown
keys. With the validation switched off, its applications even move to another
provider without a word.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SERVICES
from utils.software import SOFTWARE_NAME, SOFTWARE_REPOSITORY

if TYPE_CHECKING:
    from collections.abc import Collection, Iterator
    from pathlib import Path


GUIDE_BASE = f"{SOFTWARE_REPOSITORY.removesuffix('.git')}/blob/main"
SWITCHED_ON = " (switched on)"


@dataclass(frozen=True)
class RemovedRole:
    """
    Args:
        service: the key under ``services`` that bound an application to it.
        guide: the page that leads away from it, below :data:`GUIDE_BASE`,
            because no version that still holds the role holds the page.
        stop: the command that stops its containers and keeps its volumes. The
            clean-up of a deploy of the whole server does it too, a deploy
            with ``--id`` or without ``CLEANUP`` does not.
    """

    service: str
    guide: str
    stop: str


REMOVED_ROLES: dict[str, RemovedRole] = {
    "web-app-minio": RemovedRole(
        service="minio",
        guide="docs/administration/minio-to-seaweedfs.md",
        stop="compose --chdir /opt/compose/minio down",
    ),
}


def _declared(roles_dir: Path, application_id: str, service: str) -> Mapping[str, Any]:
    path = roles_dir / application_id / ROLE_FILE_META_SERVICES
    block = load_yaml_any(str(path), default_if_missing={}).get(service)
    return block if isinstance(block, Mapping) else {}


def _bindings(
    applications: Mapping[str, Any], service: str
) -> Iterator[tuple[str, str]]:
    """
    Args:
        applications: the ``applications`` mapping an inventory sets, unrendered.
        service: the key under ``services`` to look for.

    Yields:
        Each application that sets it, and the mark of its entry. A template
        counts as switched on, because nobody renders it here.
    """
    for application_id, config in applications.items():
        services = config.get("services") if isinstance(config, Mapping) else None
        if isinstance(services, Mapping) and service in services:
            block = services[service]
            enabled = isinstance(block, Mapping) and block.get("enabled")
            yield application_id, SWITCHED_ON if enabled else ""


def removed_role_entries(
    role: str,
    groups: Collection[str],
    applications: Mapping[str, Any],
    roles_dir: Path,
) -> list[str]:
    """
    Args:
        role: a key of :data:`REMOVED_ROLES`.
        groups: the group names of the inventory or of one host.
        applications: the ``applications`` mapping an inventory sets, unrendered.
        roles_dir: the ``roles/`` directory of this checkout. A role that
            declares the service with an ``image``, such as a custom role,
            ships it itself and is no leftover.

    Returns:
        Every entry that still names *role*, marked with :data:`SWITCHED_ON`
        where an application uses it, and the file of every role in *groups*
        that switches the service on without shipping it.
    """
    service = REMOVED_ROLES[role].service
    entries: list[str] = []
    if "image" not in _declared(roles_dir, role, service):
        if role in groups:
            entries.append(f"group {role}")
        if role in applications:
            entries.append(f"applications.{role}")
    entries.extend(
        f"applications.{application_id}.services.{service}{mark}"
        for application_id, mark in _bindings(applications, service)
        if application_id != role
        and "image" not in _declared(roles_dir, application_id, service)
    )
    for group in sorted(groups):
        block = _declared(roles_dir, group, service)
        if "image" not in block and block.get("enabled"):
            entries.append(
                f"roles/{group}/{ROLE_FILE_META_SERVICES}: {service}{SWITCHED_ON}"
            )
    return entries


def removed_role_message(role: str, entries: Collection[str]) -> str:
    """
    Args:
        role: a key of :data:`REMOVED_ROLES`.
        entries: where the settings name *role*, at least one.

    Returns:
        The message. The guide comes last, because the update report keeps only
        the end of it.
    """
    removed = REMOVED_ROLES[role]
    mark = SWITCHED_ON.strip()
    listed = "\n".join(f"  - {entry}" for entry in entries)
    return f"""{role} is no longer part of {SOFTWARE_NAME}, but the settings of this server still name it.
Nothing was changed on the server.
These entries name it:
{listed}
Do not delete them yet. An application whose entry says "{mark}" would start without its files.
Only if no entry says "{mark}" and you need no file of {role} any more:
  1. Stop it on the server if it still runs: {removed.stop}
  2. Delete the entries and start again.
In every other case, follow this guide first. It also names the version you need:
  {GUIDE_BASE}/{removed.guide}"""
