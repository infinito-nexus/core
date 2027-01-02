"""Filters that read the host probes of the constructor pre-flight."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from ansible.errors import AnsibleFilterError

from utils.preflight.families import family_errors
from utils.preflight.host import disk_usage_errors
from utils.preflight.migration import (
    kept_networks,
    migration_stacks,
    stack_containers,
    swarm_borrowed_networks,
    swarm_gateway_plan,
    swarm_migration_stacks,
    swarm_networks,
)
from utils.preflight.networks import attached_strangers
from utils.preflight.ownership import parse_labelled
from utils.preflight.plan import address_plan_errors, plan_disagreements
from utils.preflight.ports import (
    containerised_pids,
    parse_listeners,
    port_conflicts,
    probed_pids,
    suspect_pids,
)

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence


def _ports(ports: Mapping[str, Sequence[str]]) -> dict[int, list[str]]:
    return {int(port): list(owners) for port, owners in ports.items()}


def preflight_disk_usage(
    df_output: str, paths: Sequence[str], maximum: Any, minimum_free_gb: Any
) -> list[str]:
    """Every probed path whose filesystem is fuller than the limits.

    Args:
        df_output: the stdout of ``df -P -- <paths>``.
        paths: the paths ``df`` was asked about, in that order.
        maximum: the usage in percent above which a filesystem counts as full.
        minimum_free_gb: the free space in GB a filesystem above ``maximum``
            must still offer to pass.
    """
    try:
        return disk_usage_errors(
            list(paths), str(df_output), int(maximum), int(minimum_free_gb)
        )
    except ValueError as exc:
        raise AnsibleFilterError(f"preflight_disk_usage: {exc}") from exc


def preflight_port_cgroups(
    ss_output: str, ports: Mapping[str, Sequence[str]]
) -> list[str]:
    """The cgroup files of the host processes on a public port of the deploy.

    Args:
        ss_output: the stdout of ``ss -Htlnpu``.
        ports: the ``lookup('public_ports', group_names)`` mapping.

    Returns:
        ``/proc/<pid>/cgroup`` of every process other than docker's own that
        listens on one of ``ports``; empty when there is none.
    """
    try:
        listeners = parse_listeners(str(ss_output))
    except ValueError as exc:
        raise AnsibleFilterError(f"preflight_port_cgroups: {exc}") from exc
    return [f"/proc/{pid}/cgroup" for pid in suspect_pids(listeners, _ports(ports))]


def preflight_port_conflicts(
    ss_output: str, cgroup_probe: Mapping[str, Any], ports: Mapping[str, Sequence[str]]
) -> list[str]:
    """Every public port of the deploy a host process outside docker holds.

    Args:
        ss_output: the stdout of ``ss -Htlnpu``.
        cgroup_probe: the registered result of ``grep -H . <cgroup files>``
            over :func:`preflight_port_cgroups`; skipped when that was empty.
        ports: the ``lookup('public_ports', group_names)`` mapping.
    """
    try:
        listeners = parse_listeners(str(ss_output))
    except ValueError as exc:
        raise AnsibleFilterError(f"preflight_port_conflicts: {exc}") from exc
    cgroups = "" if cgroup_probe.get("skipped") else str(cgroup_probe["stdout"])
    return port_conflicts(
        listeners, containerised_pids(cgroups), _ports(ports), probed_pids(cgroups)
    )


def preflight_ip_families(
    families: Sequence[str],
    ip6: str,
    host_ipv6_addresses: Sequence[str],
    ipv6_default_routes: str,
    ula_prefix: str,
    edge: bool,
    nested: bool,
) -> list[str]:
    """Every reason the host cannot run the flavor ``NETWORK_IP_FAMILIES`` selects.

    Args:
        families: ``NETWORK_IP_FAMILIES``.
        ip6: ``networks.internet.ip6``.
        host_ipv6_addresses: ``ansible_facts['all_ipv6_addresses']``.
        ipv6_default_routes: the stdout of ``ip -6 route show default table all``.
        ula_prefix: ``NETWORK_ULA_PREFIX``.
        edge: ``IS_STACK_HOST | bool``.
        nested: ``DOCKER_IN_CONTAINER | bool``.
    """
    return family_errors(
        list(families),
        str(ip6),
        list(host_ipv6_addresses),
        str(ipv6_default_routes),
        str(ula_prefix),
        bool(edge),
        bool(nested),
    )


def preflight_address_plan(
    role_pool: str,
    docker_pools: Sequence[Mapping[str, Any]],
    tor_virtual: str,
    mesh_pool: str,
    nested_docker_pools: Sequence[Mapping[str, Any]],
    nested_docker_bip: str,
    ula_prefix: str,
) -> list[str]:
    """Every overlap between two ranges of the deployment's address plan.

    Args:
        role_pool: ``NETWORK_ROLE_INDEX_POOL``.
        docker_pools: ``NETWORK_DOCKER_ADDRESS_POOLS``.
        tor_virtual: ``NETWORK_TOR_VIRTUAL_CIDR``.
        mesh_pool: ``NETWORK_MESH_POOL``.
        nested_docker_pools: ``NETWORK_NESTED_DOCKER_ADDRESS_POOLS``.
        nested_docker_bip: ``NETWORK_NESTED_DOCKER_BIP``.
        ula_prefix: ``NETWORK_ULA_PREFIX``.
    """
    return address_plan_errors(
        str(role_pool),
        list(docker_pools),
        str(tor_virtual),
        str(mesh_pool),
        list(nested_docker_pools),
        str(nested_docker_bip),
        str(ula_prefix),
    )


def preflight_plan_agreement(
    hosts: Sequence[str], hostvars: Mapping[str, Any], names: Sequence[str]
) -> list[str]:
    """Every address plan variable the hosts of one swarm set differently.

    Args:
        hosts: ``ansible_play_hosts_all``.
        hostvars: ``hostvars``.
        names: the variables every host of the swarm derives its role
            networks from.
    """
    try:
        settings = {
            str(host): {str(name): hostvars[host][name] for name in names}
            for host in hosts
        }
    except KeyError as exc:
        raise AnsibleFilterError(
            f"preflight_plan_agreement: a host lacks {exc}"
        ) from exc
    return plan_disagreements(settings)


def _listings(results: Sequence[Mapping[str, Any]], caller: str) -> dict[str, Any]:
    try:
        return {
            str(result[result["ansible_loop_var"]]): list(result["stdout_lines"])
            for result in results
        }
    except (KeyError, TypeError) as exc:
        raise AnsibleFilterError(
            f"{caller}: unreadable container listing: {exc}"
        ) from exc


def preflight_kept_networks(
    results: Sequence[Mapping[str, Any]],
    compositions: str,
    entities: Sequence[str],
    borrowed: Sequence[str],
) -> list[str]:
    """The networks of roles outside the deploy a migration leaves alone.

    Args:
        results: as :func:`preflight_migration_stacks` takes it.
        compositions: as :func:`preflight_migration_stacks` takes it.
        entities: as :func:`preflight_migration_stacks` takes it.
        borrowed: ``lookup('network_ownership', ...).borrowed``.
    """
    return kept_networks(
        _listings(results, "preflight_kept_networks"),
        str(compositions),
        [str(entity) for entity in entities],
        [str(name) for name in borrowed],
    )


def preflight_stack_containers(
    lines: Sequence[str], stacks: Sequence[str]
) -> list[str]:
    """The running containers of the stopped stacks, oldest first.

    Args:
        lines: the lines of ``container ps``, formatted as
            ``<id>\\t<compose working dir>``.
        stacks: the ``stacks`` of :func:`preflight_migration_stacks`.
    """
    return stack_containers([str(line) for line in lines], list(stacks))


def preflight_migration_stacks(
    results: Sequence[Mapping[str, Any]],
    compositions: str,
    entities: Sequence[str],
) -> dict[str, list[str]]:
    """The compose stacks a migration stops, and the containers it cannot.

    Args:
        results: the registered loop results of ``container ps --all`` per
            moved network, formatted as ``<names>\\t<compose working dir>``.
        compositions: ``DIR_COMPOSITIONS`` resolved by ``realpath``.
        entities: ``lookup('deploy_entities', group_names)``.
    """
    return migration_stacks(
        _listings(results, "preflight_migration_stacks"),
        str(compositions),
        [str(entity) for entity in entities],
    )


def _network_inspect(probe: Mapping[str, Any], caller: str) -> list[dict[str, Any]]:
    try:
        return json.loads(str(probe["stdout"]))
    except (KeyError, TypeError, json.JSONDecodeError) as exc:
        raise AnsibleFilterError(
            f"{caller}: unreadable network inspect: {exc}"
        ) from exc


def preflight_swarm_networks(
    networks: Mapping[str, Any], relocatable: Sequence[str], replace_gateway: Any
) -> dict[str, list[str]]:
    """The networks a swarm migration empties on a host, and who removes them.

    Args:
        networks: the registered ``container network inspect`` of the host's
            networks.
        relocatable: ``lookup('network_ownership', ...).relocatable``, next
            to the borrowed ones of :func:`preflight_swarm_borrowed`.
        replace_gateway: whether the host's ``docker_gwbridge`` is removed.
    """
    return swarm_networks(
        _network_inspect(networks, "preflight_swarm_networks"),
        [str(name) for name in relocatable],
        bool(replace_gateway),
    )


def _services(results: Sequence[Mapping[str, Any]], caller: str) -> list[Any]:
    try:
        return [json.loads(str(result["stdout"])) for result in results]
    except (KeyError, TypeError, json.JSONDecodeError) as exc:
        raise AnsibleFilterError(
            f"{caller}: unreadable service inspect: {exc}"
        ) from exc


def preflight_swarm_borrowed(
    results: Sequence[Mapping[str, Any]],
    networks: Mapping[str, Any],
    borrowed: Sequence[str],
    entities: Sequence[str],
) -> list[str]:
    """The swarm networks of roles outside the deploy that a migration moves.

    Args:
        results: as :func:`preflight_swarm_migration_stacks` takes it.
        networks: as :func:`preflight_swarm_migration_stacks` takes it.
        borrowed: ``lookup('network_ownership', ...).borrowed``.
        entities: the entities every host of the play deploys.
    """
    caller = "preflight_swarm_borrowed"
    return swarm_borrowed_networks(
        _services(results, caller),
        _network_inspect(networks, caller),
        [str(name) for name in borrowed],
        [str(entity) for entity in entities],
    )


def preflight_swarm_migration_stacks(
    results: Sequence[Mapping[str, Any]],
    networks: Mapping[str, Any],
    moved: Sequence[str],
    every_stack: Any,
    entities: Sequence[str],
) -> dict[str, list[str]]:
    """The swarm stacks a migration removes, and the services it cannot.

    Args:
        results: the registered loop results of ``container service inspect
            --format '{{json .}}'`` per service of the swarm.
        networks: the registered ``container network inspect`` of the
            manager's networks.
        moved: the names of the swarm networks the migration removes.
        every_stack: whether ``docker_gwbridge`` is removed on some node.
        entities: the entities every host of the play deploys.
    """
    return swarm_migration_stacks(
        _services(results, "preflight_swarm_migration_stacks"),
        _network_inspect(networks, "preflight_swarm_migration_stacks"),
        [str(name) for name in moved],
        bool(every_stack),
        [str(entity) for entity in entities],
    )


def preflight_swarm_gateway_plan(
    nodes: Sequence[str],
    hostvars: Mapping[str, Any],
    ipv6_active: Any,
) -> dict[str, list[str]]:
    """Which swarm nodes get a ``docker_gwbridge`` of the selected flavor.

    Args:
        nodes: ``groups['svc-swarm-node']``.
        hostvars: ``hostvars``; each node holds the registered
            ``preflight_swarm_gateway`` probe.
        ipv6_active: ``NETWORK_IPV6_ACTIVE``.
    """
    if not isinstance(ipv6_active, bool):
        raise AnsibleFilterError(
            "preflight_swarm_gateway_plan: ipv6_active must be a boolean, "
            f"got {ipv6_active!r}"
        )
    probes: dict[str, str | None] = {}
    for node in nodes:
        probe = (hostvars.get(node) or {}).get("preflight_swarm_gateway")
        probes[str(node)] = (
            str(probe["stdout"]).strip() if probe and "stdout" in probe else None
        )
    try:
        return swarm_gateway_plan(probes, ipv6_active)
    except ValueError as exc:
        raise AnsibleFilterError(f"preflight_swarm_gateway_plan: {exc}") from exc


def preflight_hosts_union(
    hosts: Sequence[str], hostvars: Mapping[str, Any], name: str
) -> list[str]:
    """The sorted union of one list fact over several hosts.

    Args:
        hosts: the hosts to read.
        hostvars: ``hostvars``.
        name: the fact every host holds as a list.
    """
    union: set[str] = set()
    for host in hosts:
        facts = hostvars.get(host) or {}
        if name not in facts:
            raise AnsibleFilterError(f"preflight_hosts_union: {host} lacks {name}")
        union.update(str(entry) for entry in facts[name])
    return sorted(union)


def _network_members(
    probes: Sequence[Mapping[str, Any]],
) -> list[tuple[Mapping[str, Any], list[tuple[str, str, str]]]]:
    try:
        return [
            (probe["item"], parse_labelled(str(probe["stdout"]))) for probe in probes
        ]
    except (KeyError, TypeError, ValueError) as exc:
        raise AnsibleFilterError(f"unparsable network member probe: {exc}") from exc


def preflight_network_strangers(probes: Sequence[Mapping[str, Any]]) -> list[str]:
    """Every container that keeps a drifted network from being recreated.

    Args:
        probes: the ``results`` of ``container ps --all --filter network=<name>``
            in the ``<names>\\t<compose project>\\t<stack namespace>`` format,
            looped over the ``recreatable`` entries of
            ``lookup('network_ownership', ...)``, each with that entry as ``item``.
    """
    return [
        error
        for network, members in _network_members(probes)
        for error in attached_strangers(network["name"], network["owners"], members)
    ]


class FilterModule:
    def filters(self) -> dict[str, Any]:
        return {
            "preflight_address_plan": preflight_address_plan,
            "preflight_disk_usage": preflight_disk_usage,
            "preflight_hosts_union": preflight_hosts_union,
            "preflight_ip_families": preflight_ip_families,
            "preflight_kept_networks": preflight_kept_networks,
            "preflight_migration_stacks": preflight_migration_stacks,
            "preflight_network_strangers": preflight_network_strangers,
            "preflight_plan_agreement": preflight_plan_agreement,
            "preflight_port_cgroups": preflight_port_cgroups,
            "preflight_port_conflicts": preflight_port_conflicts,
            "preflight_stack_containers": preflight_stack_containers,
            "preflight_swarm_borrowed": preflight_swarm_borrowed,
            "preflight_swarm_gateway_plan": preflight_swarm_gateway_plan,
            "preflight_swarm_migration_stacks": preflight_swarm_migration_stacks,
            "preflight_swarm_networks": preflight_swarm_networks,
        }
