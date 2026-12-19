"""Check that the docker networks on a host belong to the roles that own them:
named after the entity, labelled with it as compose project, holding a subnet
inside each declared block and no family its role does not declare, and no
network on a subnet another role declares. A network that only left its
declared blocks, a flavor switch included, is one a migration may remove.
"""

from __future__ import annotations

import ipaddress
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

PROJECT_LABEL = "com.docker.compose.project"

Network = ipaddress.IPv4Network | ipaddress.IPv6Network


def _subnets(network: Mapping[str, Any]) -> list[Network]:
    configs = (network.get("IPAM") or {}).get("Config") or []
    return [
        ipaddress.ip_network(config["Subnet"], strict=False)
        for config in configs
        if config.get("Subnet")
    ]


Claim = tuple[str, list[Network]]


def _within(subnets: list[Network], block: Network) -> bool:
    held = [entry for entry in subnets if entry.version == block.version]
    return bool(held) and all(entry.subnet_of(block) for entry in held)


def _satisfies(subnets: list[Network], blocks: list[Network]) -> bool:
    versions = {block.version for block in blocks}
    return all(_within(subnets, block) for block in blocks) and all(
        entry.version in versions for entry in subnets
    )


def _owners(
    declared: Mapping[str, Iterable[tuple[str, str, str]]],
) -> dict[str, list[Claim]]:
    return {
        entity: [
            (
                role,
                [ipaddress.ip_network(entry) for entry in (subnet, subnet6) if entry],
            )
            for role, subnet, subnet6 in sorted(claims)
        ]
        for entity, claims in sorted(declared.items())
    }


def _project(network: Mapping[str, Any]) -> str:
    return (network.get("Labels") or {}).get(PROJECT_LABEL, "")


def _drifted(subnets: list[Network], claims: list[Claim]) -> bool:
    return not any(_satisfies(subnets, blocks) for _, blocks in claims)


def _foreign(project: str, name: str, claims: list[Claim]) -> bool:
    return bool(project) and project not in {name} | {role for role, _ in claims}


def relocatable_networks(
    networks: Iterable[Mapping[str, Any]],
    declared: Mapping[str, Iterable[tuple[str, str, str]]],
) -> list[str]:
    """The networks a migration removes so the deploy recreates them.

    Args:
        networks: ``docker network inspect`` objects of every network on the host.
        declared: entity name -> every (role id, IPv4 subnet, IPv6 /64), as
            :func:`ownership_errors` takes it.

    Returns:
        The sorted names of the networks :func:`ownership_errors` reports as
        drifted from every subnet their entity declares, without the ones
        whose compose project label names another project.
    """
    owners = _owners(declared)
    relocatable = []
    for network in networks:
        name = str(network.get("Name", ""))
        claims = owners.get(name)
        if (
            claims
            and _drifted(_subnets(network), claims)
            and not _foreign(_project(network), name, claims)
        ):
            relocatable.append(name)
    return sorted(relocatable)


def ownership_errors(
    networks: Iterable[Mapping[str, Any]],
    declared: Mapping[str, Iterable[tuple[str, str, str]]],
) -> list[str]:
    """Every way the host's networks contradict the roles that own them.

    Args:
        networks: ``docker network inspect`` objects of every network on the host.
        declared: entity name -> every (role id, IPv4 subnet, IPv6 /64) of the
            roles the host deploys on that entity; the /64 is empty while the
            role's network stays IPv4 only. Roles sharing an entity (a UI role
            beside its service) each pass with their own subnets; a network
            created before its role's block was widened passes while it stays
            inside the block.

    Returns:
        One message per contradiction; empty when every network belongs to
        its entity and no network occupies a subnet another role declares.
        A network holding a family its role does not declare, or missing one
        it declares, has drifted. A network named after its entity without
        any compose project label, or labelled with a declaring role id as
        older deploys did, passes on its subnets alone; a label naming
        another project fails.
    """
    owners = _owners(declared)
    errors: list[str] = []
    for network in networks:
        name = str(network.get("Name", ""))
        subnets = _subnets(network)
        project = _project(network)
        if name in owners:
            claims = owners[name]
            if _drifted(subnets, claims):
                listing = ", ".join(str(entry) for entry in subnets) or "no subnet"
                expected = " or ".join(
                    f"{role} declares {' and '.join(str(block) for block in blocks)}"
                    for role, blocks in claims
                )
                errors.append(f"network '{name}' holds {listing}, but {expected}")
            if _foreign(project, name, claims):
                errors.append(
                    f"network '{name}' belongs to compose project '{project}', "
                    f"but it is the network of {' or '.join(role for role, _ in claims)}"
                )
        for entity, claims in owners.items():
            if entity in (name, project):
                continue
            for role, blocks in claims:
                clash = [
                    str(entry)
                    for entry in subnets
                    for block in blocks
                    if entry.version == block.version and entry.overlaps(block)
                ]
                if clash:
                    errors.append(
                        f"network '{name}' occupies {', '.join(clash)}, which {role} "
                        f"declares for its network '{entity}'"
                    )
    return errors
