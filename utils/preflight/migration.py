"""Plan which networks a migration moves and which stacks it stops for that."""

from __future__ import annotations

from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Any

from utils.networks.gwbridge import ACTION_CREATE, ACTION_REPLACE, gateway_action
from utils.preflight.ownership import STACK_LABEL

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

SCOPE_SWARM = "swarm"


def migration_stacks(
    listings: Mapping[str, Iterable[str]],
    compositions: str,
    entities: Iterable[str],
) -> dict[str, list[str]]:
    """Split the containers on the moved networks by the stack that holds them.

    Args:
        listings: network name -> the lines of ``container ps --all --filter
            network=<name>``, formatted as ``<names>\\t<compose working dir>``,
            optionally followed by ``\\t<swarm stack namespace>``. A container
            with a stack namespace is a swarm task, which
            :func:`swarm_migration_stacks` plans.
        compositions: ``DIR_COMPOSITIONS`` with every symbolic link resolved,
            as the compose wrapper resolves an instance directory.
        entities: the entities whose stacks the deploy brings up again; a
            stack directory is named after its entity.

    Returns:
        ``stacks``: the sorted compose working directories directly below
        ``compositions``, which the migration stops.
        ``stranded``: the sorted stacks among them whose entity the deploy
        does not bring up again.
        ``strangers``: one entry per container no such stack holds, which the
        migration must not touch.
    """
    base = PurePosixPath(compositions)
    returning = set(entities)
    stacks: set[str] = set()
    strangers: list[str] = []
    for network, lines in sorted(listings.items()):
        for line in lines:
            name, _, rest = line.partition("\t")
            working_dir, _, namespace = rest.partition("\t")
            if namespace:
                continue
            if working_dir and PurePosixPath(working_dir).parent == base:
                stacks.add(working_dir)
            else:
                strangers.append(f"container '{name}' on network '{network}'")
    return {
        "stacks": sorted(stacks),
        "stranded": sorted(
            stack for stack in stacks if PurePosixPath(stack).name not in returning
        ),
        "strangers": strangers,
    }


def kept_networks(
    listings: Mapping[str, Iterable[str]],
    compositions: str,
    entities: Iterable[str],
    borrowed: Iterable[str],
) -> list[str]:
    """The networks of roles outside the deploy that the migration leaves alone.

    Args:
        listings: as :func:`migration_stacks` takes it.
        compositions: as :func:`migration_stacks` takes it.
        entities: as :func:`migration_stacks` takes it.
        borrowed: the drifted networks of roles the host does not deploy.

    Returns:
        The sorted networks among ``borrowed`` that hold a container of a
        stack the deploy does not bring up again, or of none.
    """
    returning = list(entities)
    kept = []
    for network in borrowed:
        plan = migration_stacks({network: listings[network]}, compositions, returning)
        if plan["stranded"] or plan["strangers"]:
            kept.append(network)
    return sorted(kept)


def stack_containers(lines: Iterable[str], stacks: Iterable[str]) -> list[str]:
    """The containers a migration stops, in the order it starts them again.

    Args:
        lines: the output of ``container ps``, newest container first,
            formatted as ``<id>\\t<compose working dir>``.
        stacks: ``stacks`` of :func:`migration_stacks`.

    Returns:
        The ids of the containers of ``stacks``, oldest first: compose creates
        a container after the ones it depends on.
    """
    held = set(stacks)
    return [
        container
        for container, _, working_dir in (line.partition("\t") for line in lines)
        if working_dir in held
    ][::-1]


def swarm_networks(
    networks: Iterable[Mapping[str, Any]],
    relocatable: Iterable[str],
    replace_gateway: bool,
) -> dict[str, list[str]]:
    """Sort the networks a swarm migration touches on one host by who removes them.

    Args:
        networks: ``docker network inspect`` objects of every network on the host.
        relocatable: the networks
            :func:`utils.preflight.networks.relocatable_networks` returns for
            the host, next to the borrowed ones the manager moves.
        replace_gateway: whether the host's ``docker_gwbridge`` is removed,
            which needs every container on a swarm network of the host gone.

    Returns:
        ``emptied``: the sorted networks whose containers the migration stops
        on the host. ``local``: the sorted relocatable networks of the host
        alone, which the host removes. ``swarm``: the sorted relocatable swarm
        networks, which only a manager removes.
    """
    scopes = {
        str(network.get("Name", "")): network.get("Scope") for network in networks
    }
    moved = set(relocatable) & set(scopes)
    swarm = {name for name, scope in scopes.items() if scope == SCOPE_SWARM}
    return {
        "emptied": sorted(moved | swarm if replace_gateway else moved),
        "local": sorted(name for name in moved if scopes.get(name) != SCOPE_SWARM),
        "swarm": sorted(moved & swarm),
    }


def _service_targets(service: Mapping[str, Any]) -> set[str]:
    spec = service.get("Spec") or {}
    attachments = (spec.get("TaskTemplate") or {}).get("Networks") or []
    return {
        str(attachment.get("Target", ""))
        for attachment in attachments
        if attachment.get("Target")
    }


def swarm_migration_stacks(
    services: Iterable[Mapping[str, Any]],
    networks: Iterable[Mapping[str, Any]],
    moved: Iterable[str],
    every_stack: bool,
    entities: Iterable[str],
) -> dict[str, list[str]]:
    """Split the swarm services a migration touches by the stack that holds them.

    Args:
        services: ``docker service inspect`` objects of every service of the swarm.
        networks: ``docker network inspect`` objects of the manager's networks,
            to match a moved network's name to the id a service spec holds.
        moved: the names of the swarm networks the migration removes.
        every_stack: whether the migration also replaces ``docker_gwbridge``,
            which needs every service of the swarm stopped.
        entities: the entities whose stacks the deploy brings up again; a
            stack is named after its entity.

    Returns:
        ``stacks``: the sorted stack namespaces the migration stops.
        ``services``: the sorted names of every service of those stacks,
        which the migration removes.
        ``stranded``: the sorted stacks whose entity the deploy does not
        bring up again.
        ``strangers``: one entry per service outside every stack that the
        migration would have to stop, which it must not touch.
    """
    moved_names = set(moved)
    targets = moved_names | {
        str(network.get("Id", ""))
        for network in networks
        if network.get("Name") in moved_names and network.get("Id")
    }
    returning = set(entities)
    members: dict[str, str] = {}
    stacks: set[str] = set()
    strangers: list[str] = []
    for service in services:
        spec = service.get("Spec") or {}
        name = str(spec.get("Name", ""))
        stack = str((spec.get("Labels") or {}).get(STACK_LABEL, ""))
        if stack:
            members[name] = stack
        if not (every_stack or _service_targets(service) & targets):
            continue
        if stack:
            stacks.add(stack)
        elif every_stack:
            strangers.append(f"service '{name}' outside every stack")
        else:
            strangers.append(f"service '{name}' on a moved network")
    return {
        "stacks": sorted(stacks),
        "services": sorted(name for name, stack in members.items() if stack in stacks),
        "stranded": sorted(stacks - returning),
        "strangers": sorted(strangers),
    }


def swarm_borrowed_networks(
    services: Iterable[Mapping[str, Any]],
    networks: Iterable[Mapping[str, Any]],
    borrowed: Iterable[str],
    entities: Iterable[str],
) -> list[str]:
    """The swarm networks of roles outside the deploy that the migration moves.

    Args:
        services: as :func:`swarm_migration_stacks` takes it.
        networks: as :func:`swarm_migration_stacks` takes it.
        borrowed: the drifted networks of roles the host does not deploy.
        entities: as :func:`swarm_migration_stacks` takes it.

    Returns:
        The sorted swarm networks among ``borrowed`` that only services of
        stacks the deploy brings up again use.
    """
    held = list(services)
    known = list(networks)
    returning = list(entities)
    swarm = {entry.get("Name") for entry in known if entry.get("Scope") == SCOPE_SWARM}
    moved = []
    for network in borrowed:
        plan = swarm_migration_stacks(held, known, [network], False, returning)
        if network in swarm and not (plan["stranded"] or plan["strangers"]):
            moved.append(network)
    return sorted(moved)


def swarm_gateway_plan(
    probes: Mapping[str, str | None],
    ipv6_active: bool,
) -> dict[str, list[str]]:
    """Which swarm nodes get a ``docker_gwbridge`` of the selected flavor.

    Args:
        probes: swarm node -> the ``{{.IPv6}}`` column of its
            ``docker_gwbridge``, as :func:`utils.networks.gwbridge.gateway_action`
            takes it; ``None`` when the node did not probe it.
        ipv6_active: whether ``NETWORK_IP_FAMILIES`` holds ``ipv6``.

    Returns:
        ``remove``: the sorted nodes whose bridge holds the other flavor's
        families. ``create``: the sorted nodes that get a dual-stack bridge
        afterwards, the removed ones included; empty in ``legacy``, where
        Docker creates the IPv4-only bridge itself.

    Raises:
        ValueError: a node did not probe its bridge, because it is not part
            of the play or has no container CLI, or a probe returned
            something else.
    """
    missing = sorted(node for node, probe in probes.items() if probe is None)
    if missing:
        raise ValueError(
            f"--migrate in swarm mode needs every swarm node in the play with "
            f"docker installed, but {', '.join(missing)} did not probe docker_gwbridge"
        )
    actions: dict[str, str] = {}
    for node, probe in sorted(probes.items()):
        try:
            actions[node] = gateway_action(str(probe), ipv6_active)
        except ValueError as exc:
            raise ValueError(f"{node}: {exc}") from exc
    remove = [node for node, action in actions.items() if action == ACTION_REPLACE]
    create = [node for node, action in actions.items() if action == ACTION_CREATE]
    return {
        "remove": remove,
        "create": sorted(create + remove) if ipv6_active else [],
    }
