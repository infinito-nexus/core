from __future__ import annotations

import ipaddress
from typing import TYPE_CHECKING, Any

from utils.preflight.ownership import STACK_LABEL

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

PROJECT_LABEL = "com.docker.compose.project"
LOCAL_SCOPE = "local"
SWARM_SCOPE = "swarm"

Network = ipaddress.IPv4Network | ipaddress.IPv6Network


def _subnets(network: Mapping[str, Any]) -> list[Network]:
    configs = (network.get("IPAM") or {}).get("Config") or []
    return [
        ipaddress.ip_network(config["Subnet"], strict=False)
        for config in configs
        if config.get("Subnet")
    ]


def _within(subnets: list[Network], block: Network) -> bool:
    held = [entry for entry in subnets if entry.version == block.version]
    return bool(held) and all(entry.subnet_of(block) for entry in held)


def _owners(
    declared: Mapping[str, Iterable[tuple[str, str]]],
) -> dict[str, list[tuple[str, Network]]]:
    return {
        entity: [
            (role, ipaddress.ip_network(subnet)) for role, subnet in sorted(claims)
        ]
        for entity, claims in sorted(declared.items())
    }


def _drifted(subnets: list[Network], claims: list[tuple[str, Network]]) -> bool:
    return not any(_within(subnets, subnet) for _, subnet in claims)


def recreatable_networks(
    networks: Iterable[Mapping[str, Any]],
    declared: Mapping[str, Iterable[tuple[str, str]]],
    former: Mapping[str, Iterable[str]],
) -> dict[str, list[str]]:
    """The own networks the pre-flight removes so the deploy recreates them.

    Args:
        networks: ``docker network inspect`` objects of every network on the host.
        declared: entity name -> every (role id, declared subnet), as
            :func:`ownership_errors` takes it.
        former: entity name -> the compose projects older releases started
            its stack under.

    Returns:
        Network name -> the compose projects that own it (its entity, every
        declaring role id and its former projects), for every network of
        ``Scope`` ``local`` named after its entity that is labelled with a
        former project, or holds no declared subnet and is labelled with no
        other compose project. A swarm-scoped network is left out: its
        attachments are services of a stack, which a container removal does
        not take off it; :func:`removable_stacks` lists those.
    """
    owners = _owners(declared)
    recreatable: dict[str, list[str]] = {}
    for network in networks:
        name = str(network.get("Name", ""))
        claims = owners.get(name)
        if not claims or network.get("Scope") != LOCAL_SCOPE:
            continue
        renamed = set(former.get(name, ()))
        projects = sorted({name} | {role for role, _ in claims} | renamed)
        project = (network.get("Labels") or {}).get(PROJECT_LABEL, "")
        if project and project not in projects:
            continue
        if project in renamed or _drifted(_subnets(network), claims):
            recreatable[name] = projects
    return recreatable


def removable_stacks(
    networks: Iterable[Mapping[str, Any]],
    declared: Mapping[str, Iterable[tuple[str, str]]],
) -> list[dict[str, str]]:
    """The own stacks the pre-flight removes so the deploy recreates them.

    Args:
        networks: ``docker network inspect`` objects of every network on the host.
        declared: entity name -> every (role id, declared subnet), as
            :func:`ownership_errors` takes it.

    Returns:
        ``stack``, ``name`` and ``id`` of every network that goes with such
        a stack: one whose network of ``Scope`` ``swarm`` is named after its
        entity, carries that name as stack namespace and holds no declared
        subnet.
    """
    owners = _owners(declared)
    held = [
        ((network.get("Labels") or {}).get(STACK_LABEL), network)
        for network in networks
        if network.get("Scope") == SWARM_SCOPE
    ]
    stacks = {
        stack
        for stack, network in held
        if stack in owners
        and stack == network["Name"]
        and _drifted(_subnets(network), owners[stack])
    }
    return [
        {"stack": stack, "name": network["Name"], "id": network["Id"]}
        for stack, network in held
        if stack in stacks
    ]


def _stranger(name: str, kind: str, member: str, project: str, namespace: str) -> str:
    held = " and ".join(
        label
        for label in (
            f"compose project '{project}'" if project else "",
            f"stack '{namespace}'" if namespace else "",
        )
        if label
    )
    return (
        f"network '{name}' has to be recreated, but {kind} "
        f"'{member}' of {held or 'no compose project or stack'} is attached "
        f"to it, so the pre-flight does not recreate the network"
    )


def attached_strangers(
    name: str,
    owners: Iterable[str],
    members: Iterable[tuple[str, str, str]],
    stack: str = "",
) -> list[str]:
    """Every container on a network the pre-flight must not remove.

    Args:
        name: the network, a key of :func:`recreatable_networks` or of
            :func:`removable_stacks`.
        owners: the compose projects that own a local network.
        members: ``(name, compose project, stack namespace)`` of every
            container attached to it, as
            :func:`utils.preflight.ownership.parse_labelled` returns them.
        stack: the stack removed with a swarm network, empty for a local one.

    Returns:
        One message per container whose compose project is none of
        ``owners`` and that is no task of ``stack``: a container of another
        project or stack, one without labels, or a swarm task on a local
        network, which its service would restart on the old network.
    """
    owned = set(owners)
    return [
        _stranger(name, "container", container, project, namespace)
        for container, project, namespace in members
        if project not in owned and not (stack and namespace == stack)
    ]


def service_strangers(
    removed: Iterable[Mapping[str, str]],
    services: Iterable[tuple[str, str, Iterable[str]]],
) -> list[str]:
    """Every swarm service that keeps the network of a removed stack in use.

    Args:
        removed: the networks that go, as :func:`removable_stacks` returns them.
        services: ``(name, stack namespace, networks)`` of every service of
            the swarm; a network is named by its id or its name.

    Returns:
        One message per service of another stack, or of none, on one of the
        networks.
    """
    return [
        _stranger(network["name"], "service", service, "", namespace)
        for service, namespace, networks in services
        for network in removed
        if namespace != network["stack"]
        and {network["name"], network["id"]} & set(networks)
    ]


def ownership_errors(
    networks: Iterable[Mapping[str, Any]],
    declared: Mapping[str, Iterable[tuple[str, str]]],
) -> list[str]:
    """Every way the host's networks contradict the roles that own them.

    Args:
        networks: ``docker network inspect`` objects of every network on the host.
        declared: entity name -> every (role id, declared subnet) of the roles
            the host deploys on that entity. Roles sharing an entity (a UI role
            beside its service) each pass with their own subnet; a network
            created before its role's block was widened passes while it stays
            inside the block.

    Returns:
        One message per contradiction; empty when every network belongs to
        its entity and no network occupies a subnet another role declares.
        A network named after its entity without any compose project label,
        or labelled with a declaring role id as older deploys did, passes on
        its subnet alone; a label naming another project fails. A drifted
        swarm-scoped network names the stack to remove, for a deploy that
        does not run every role of :func:`removable_stacks` on it.
    """
    owners = _owners(declared)
    errors: list[str] = []
    for network in networks:
        name = str(network.get("Name", ""))
        subnets = _subnets(network)
        project = (network.get("Labels") or {}).get(PROJECT_LABEL, "")
        if name in owners:
            claims = owners[name]
            if _drifted(subnets, claims):
                versions = {subnet.version for _, subnet in claims}
                listing = (
                    ", ".join(
                        str(entry) for entry in subnets if entry.version in versions
                    )
                    or "no subnet"
                )
                expected = " or ".join(
                    f"{role} declares {subnet}" for role, subnet in claims
                )
                swarm = (
                    f" (a swarm network: 'docker stack rm {name}' removes it "
                    f"with its stack, then the deploy recreates both)"
                    if network.get("Scope") == SWARM_SCOPE
                    else ""
                )
                errors.append(
                    f"network '{name}' holds {listing}, but {expected}{swarm}"
                )
            if project and project not in {name} | {role for role, _ in claims}:
                errors.append(
                    f"network '{name}' belongs to compose project '{project}', "
                    f"but it is the network of {' or '.join(role for role, _ in claims)}"
                )
        for entity, claims in owners.items():
            if entity in (name, project):
                continue
            for role, subnet in claims:
                clash = [
                    str(entry)
                    for entry in subnets
                    if entry.version == subnet.version and entry.overlaps(subnet)
                ]
                if clash:
                    errors.append(
                        f"network '{name}' occupies {', '.join(clash)}, which {role} "
                        f"declares for its network '{entity}'"
                    )
    return errors
