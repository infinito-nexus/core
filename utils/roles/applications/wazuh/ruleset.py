from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from utils.roles.applications.wazuh.monitoring import (
    NONE,
    ROLE_PREFIXES,
    STDOUT,
    WATCHER,
    declared,
    log_of,
)
from utils.roles.deploy import role_has_stack

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable
    from pathlib import Path

UNIT = "unit:"
_SUFFIXES = (".service", ".scope")


def image_powers(
    powers: Mapping[str, list[str]],
    services_of: Callable[[str], Mapping[str, Any]],
) -> dict[str, list[str]]:
    """
    Args:
        powers: what the containers of a role may do beyond their borders.
        services_of: returns the services a role declares.

    Returns:
        The same per image, without its version, for the roles whose containers
        name no application because the platform starts them for itself.
    """
    return {
        service["image"]: allowed
        for role, allowed in powers.items()
        if not role.startswith(ROLE_PREFIXES)
        for service in services_of(role).values()
        if isinstance(service, Mapping) and service.get("image")
    }


def unit_name(log: str, deployed: Callable[[str], str]) -> str:
    """
    Args:
        log: the ``log`` of a monitoring contract.
        deployed: returns the full name of a unit the platform writes itself,
            by the name its role hands over.

    Returns:
        The systemd unit it names, with its suffix; empty when it names none.
        A name with a suffix is one a package installs and stays as it is.
    """
    if not log.startswith(UNIT):
        return ""
    unit = log.removeprefix(UNIT)
    return unit if unit.endswith(_SUFFIXES) else deployed(unit)


def watched_applications(
    roles: Iterable[str],
    contract_of: Callable[[str], object],
    roles_dir: Path,
    profile: str,
    *,
    deployed: Callable[[str], str],
    flavor_of: Callable[[str], object],
) -> list[dict[str, Any]]:
    """
    Args:
        roles: the roles of an inventory or of one host.
        contract_of: returns what a role declares as ``monitoring``, with what
            the inventory changes in it, ``None`` for nothing.
        roles_dir: the ``roles/`` directory of a checkout.
        profile: the profile of a role that declares none.
        deployed: returns the full name of a unit the platform writes itself.
        flavor_of: returns the flavor a role runs in; asked only for a role
            whose contract names one source per flavor.

    Returns:
        ``{application, log, unit, profile}`` of every application Wazuh reads,
        sorted by name. A role that declares no ``log`` is read when it has a
        container. :data:`~utils.roles.applications.wazuh.monitoring.WATCHER`
        and groups that are no role are left out.

    Raises:
        ValueError: a contract holds a value it must not hold.
    """
    found = []
    for role in sorted(set(roles)):
        if role == WATCHER or not role.startswith(ROLE_PREFIXES):
            continue
        if not (roles_dir / role).is_dir():
            continue
        contract = contract_of(role)
        container = role_has_stack(roles_dir / role)
        try:
            log = declared(contract, "log", STDOUT if container else NONE)
            if isinstance(log, Mapping):
                log = log_of(log, flavor_of(role))
            chosen = declared(contract, "profile", profile)
        except ValueError as exc:
            raise ValueError(f"{role}: {exc}") from exc
        if log != NONE:
            found.append(
                {
                    "application": role,
                    "log": log.partition(":")[0],
                    "unit": unit_name(log, deployed),
                    "profile": chosen,
                }
            )
    return found
