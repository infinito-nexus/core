"""
Usage:

    {{ lookup('kubernetes_backup_apps', lookup('application_closure', group_names)) }}
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ansible.errors import AnsibleError
from ansible.plugins.loader import lookup_loader
from ansible.plugins.lookup import LookupBase

from utils.kubernetes.backup.directory import ENGINE as DIRECTORY
from utils.kubernetes.backup.directory import WHOLE
from utils.kubernetes.model import dns_label
from utils.kubernetes.roles import kubernetes_roles
from utils.roles.applications.services.database import (
    get_compose_services,
    get_database_service_config,
    resolve_database_service_key,
)
from utils.roles.db.kubernetes import cluster_name
from utils.roles.entity.name import entity_name

if TYPE_CHECKING:
    from collections.abc import Mapping

EMBEDDED = "database"


def _declaring(services: Mapping[str, Any], key: str, value: bool) -> list[str]:
    """
    Args:
        services: the services of a role.
        key: a key below ``backup`` of a service.
        value: what it has to say.

    Returns:
        The names in the cluster of the services that say so.
    """
    return sorted(
        dns_label(name, name)
        for name, service in services.items()
        if (service.get("backup") or {}).get(key) is value
    )


def _central(
    applications: Mapping[str, Any], role: str, engine: str
) -> list[dict[str, str]]:
    """
    Args:
        applications: the merged configuration of every role.
        role: the role id.
        engine: the engine it shares with other apps.

    Returns:
        The fields of ``utils.kubernetes.backup.settings.Central``. None for the
        role of the engine, which is no app with a database in it, except for
        OpenLDAP, whose one directory belongs to nobody else.

    Raises:
        ValueError: nobody could dump the database, because the role of the
            engine names no cluster.
    """
    provider = f"svc-db-{engine}"
    name = entity_name(role)
    if role == provider:
        if engine != DIRECTORY:
            return []
        name = WHOLE
    return [
        {
            "role": provider,
            "cluster": cluster_name(applications, provider, engine),
            "engine": engine,
            "name": name,
        }
    ]


def backup_app(applications: Mapping[str, Any], role: str) -> dict[str, Any]:
    """
    Args:
        applications: the merged configuration of every role.
        role: the role id.

    Returns:
        The fields of ``utils.kubernetes.backup.settings.App`` beside its name.
        The database a role brings itself is its service and its volume
        ``EMBEDDED``.

    Raises:
        ValueError: the role enables two databases, or one that no backup saves.
    """
    services = get_compose_services(applications, role)
    volumes = applications.get(role, {}).get("volumes") or {}
    engine = resolve_database_service_key(applications, role)
    is_shared = get_database_service_config(applications, role).get("shared")
    return {
        "left_out": sorted(
            dns_label(name, name)
            for name, volume in volumes.items()
            if (volume or {}).get("backup") is False
        ),
        "unsaved": _declaring(services, "disabled", True),
        "running": _declaring(services, "stop_required", False),
        "databases": [{"service": EMBEDDED, "engine": engine, "claim": EMBEDDED}]
        if engine and not is_shared
        else [],
        "central": _central(applications, role, DIRECTORY)
        if role == f"svc-db-{DIRECTORY}"
        else _central(applications, role, engine)
        if is_shared
        else [],
    }


class LookupModule(LookupBase):
    def run(
        self,
        terms: list[Any],
        variables: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> list[dict[str, Any]]:
        """
        Args:
            terms: one list of role ids. Those that do not run in the cluster
                are left out.
            variables: the variables of the play.

        Returns:
            One mapping from each role to what ``backup_app`` says about it.
        """
        applications = lookup_loader.get(
            "applications", loader=self._loader, templar=self._templar
        ).run([], variables=variables)[0]
        try:
            return [
                {
                    role: backup_app(applications, role)
                    for role in kubernetes_roles(terms[0])
                }
            ]
        except ValueError as exc:
            raise AnsibleError(f"kubernetes_backup_apps: {exc}") from exc
