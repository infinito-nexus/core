from __future__ import annotations

import ipaddress
import json
from typing import TYPE_CHECKING, Any

from utils.cache.yaml import load_yaml_any
from utils.networks.mesh import interfaces
from utils.packages.facts import distribution_and_family
from utils.packages.registry import build_registry, project_root_from_env, resolve
from utils.roles.applications.config import get
from utils.roles.mapping import ROLE_FILE_META_SERVICES
from utils.roles.validation.invokable import types_from_group_names

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping
    from pathlib import Path

AGENT = "wazuh-agent"
STATE = ("sys-svc-wazuh-agent", "services.svc-wazuh-agent.state")
PORT = ("web-app-wazuh", "services.wazuh.ports.public.api")
LOOPBACK = {"ipv4": "127.0.0.1", "ipv6": "::1"}
STAMP_FIELDS = {
    "manager": "the address of the manager changed",
    "authority": "the certificate authority of the manager changed",
    "revision": "the key revision changed",
}


def agent_sources(answers: Iterable[str]) -> dict[str, list[str]]:
    """
    Args:
        answers: what ``getent ahosts`` printed per host of the inventory; a
            host nobody can resolve printed nothing.

    Returns:
        The addresses the agent port answers, sorted per ``ipv4`` and ``ipv6``.
        Each family holds at least its loopback address.
    """
    found = {family: {address} for family, address in LOOPBACK.items()}
    for answer in answers:
        for line in answer.splitlines():
            written = line.split(maxsplit=1)
            if not written or "%" in written[0]:
                continue
            address = ipaddress.ip_address(written[0])
            if not address.is_loopback:
                found[f"ipv{address.version}"].add(str(address))
    return {
        family: sorted(addresses, key=lambda text: int(ipaddress.ip_address(text)))
        for family, addresses in found.items()
    }


def served_hosts(
    hosts: Iterable[str], managers: list[str], manager: str, swarm: bool
) -> list[str]:
    """
    Args:
        hosts: the hosts a deploy runs for.
        managers: the hosts that deploy Wazuh, in the order of the inventory.
        manager: the one of them whose manager is asked.
        swarm: whether one manager serves every host.

    Returns:
        The hosts whose agents belong to this manager.
    """
    return [
        host
        for host in hosts
        if swarm or manager == (host if host in managers else managers[0])
    ]


def watched_hosts(
    hosts: Iterable[str],
    hostvars: Mapping[str, Mapping[str, Any]],
    project_root: Path | None = None,
) -> list[str]:
    """
    Args:
        hosts: the hosts whose agents belong to one manager.
        hostvars: the variables and facts of every host.
        project_root: repository root holding the package registry.

    Returns:
        The hosts that have to have an agent, sorted: no workstation that
        serves nothing, no host the vendor has no package for, and none whose
        agent is switched off.
    """
    root = project_root or project_root_from_env()
    package = build_registry(root)[AGENT]
    return sorted(
        host
        for host in hosts
        if _serves(hostvars[host]["group_names"])
        and resolve(
            package, *distribution_and_family(hostvars[host]["ansible_facts"])
        ).names
        and _setting(hostvars[host].get("applications"), *STATE, root) == "present"
    )


def _serves(group_names: Iterable[str]) -> bool:
    types = types_from_group_names(group_names)
    return "server" in types or "workstation" not in types


def agent_port(
    applications: Mapping[str, Any] | None, project_root: Path | None = None
) -> Any:
    """
    Args:
        applications: the ``applications`` of the host the manager runs on,
            ``None`` when it has none.
        project_root: repository root holding the roles.

    Returns:
        The port that manager answers its agents at.
    """
    return _setting(applications, *PORT, project_root or project_root_from_env())


def _setting(
    applications: Mapping[str, Any] | None,
    application_id: str,
    path: str,
    project_root: Path,
) -> Any:
    services = project_root / "roles" / application_id / ROLE_FILE_META_SERVICES
    declared = {application_id: {"services": load_yaml_any(str(services))}}
    return get(
        applications or {},
        application_id,
        path,
        strict=False,
        default=get(declared, application_id, path),
        skip_missing_app=True,
    )


def mesh_addresses(applications: Mapping[str, Any] | None, host: str) -> list[str]:
    """
    Args:
        applications: the ``applications`` of the host, ``None`` when it has none.
        host: its inventory hostname.

    Returns:
        The address of the host on every mesh it joined.
    """
    return [
        entry["address"]
        for entry in interfaces(applications)
        if entry.get("host") == host and entry.get("address")
    ]


def alternative_names(names: Iterable[str]) -> str:
    """
    Args:
        names: host names and addresses a listener is dialled by; empty ones
            and repetitions are skipped.

    Returns:
        The names as openssl writes a ``subjectAltName``.
    """
    wanted = dict.fromkeys(name for name in names if name)
    return ",".join(f"{_kind(name)}:{name}" for name in wanted)


def _kind(name: str) -> str:
    try:
        ipaddress.ip_address(name)
    except ValueError:
        return "DNS"
    return "IP"


def endpoint_host(name: str) -> str:
    """
    Args:
        name: host name or address of the manager.

    Returns:
        The name as it stands in front of a port, an IPv6 address in brackets.
    """
    return f"[{name}]" if ":" in name else name


def enrolment_reason(
    held: str, stamp: str, wanted: Mapping[str, Any], listed: Iterable[Mapping]
) -> str:
    """
    Args:
        held: first line of the agent's key file, reduced to id and name; empty
            when the host has no key.
        stamp: the JSON object the last enrolment left on the host, or empty.
        wanted: the ``manager``, ``authority`` and ``revision`` the host has to
            be enrolled with.
        listed: the agents the manager lists under the name of the host.

    Returns:
        Why the host has to be enrolled again, empty when its key is good.
    """
    identity = held.split()
    if not identity:
        return "the host has no key"
    numbers = [str(agent["id"]) for agent in listed]
    if identity[0] not in numbers:
        return f"the manager does not list agent {identity[0]}"
    if len(numbers) > 1:
        return f"the manager lists the agents {', '.join(numbers)} under its name"
    if not stamp.strip():
        return "nothing records how the host was enrolled"
    recorded = json.loads(stamp)
    return next(
        (
            reason
            for field, reason in STAMP_FIELDS.items()
            if str(recorded.get(field)) != str(wanted[field])
        ),
        "",
    )
