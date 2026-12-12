"""Filters that read the host probes of the constructor pre-flight."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ansible.errors import AnsibleFilterError

from utils.preflight.families import family_errors
from utils.preflight.host import disk_usage_errors
from utils.preflight.migration import migration_stacks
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
    swarm: bool,
    nested: bool,
) -> list[str]:
    """Every reason the host cannot run the flavor ``NETWORK_IP_FAMILIES`` selects.

    Args:
        families: ``NETWORK_IP_FAMILIES``.
        ip6: ``networks.internet.ip6``.
        host_ipv6_addresses: ``ansible_facts['all_ipv6_addresses']``.
        ipv6_default_routes: the stdout of ``ip -6 route show default table all``.
        ula_prefix: ``NETWORK_ULA_PREFIX``.
        swarm: ``IS_SWARM_MODE | bool``.
        nested: ``DOCKER_IN_CONTAINER | bool``.
    """
    return family_errors(
        list(families),
        str(ip6),
        list(host_ipv6_addresses),
        str(ipv6_default_routes),
        str(ula_prefix),
        bool(swarm),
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
    try:
        listings = {
            str(result[result["ansible_loop_var"]]): list(result["stdout_lines"])
            for result in results
        }
    except (KeyError, TypeError) as exc:
        raise AnsibleFilterError(
            f"preflight_migration_stacks: unreadable container listing: {exc}"
        ) from exc
    return migration_stacks(
        listings, str(compositions), [str(entity) for entity in entities]
    )


class FilterModule:
    def filters(self) -> dict[str, Any]:
        return {
            "preflight_address_plan": preflight_address_plan,
            "preflight_disk_usage": preflight_disk_usage,
            "preflight_ip_families": preflight_ip_families,
            "preflight_migration_stacks": preflight_migration_stacks,
            "preflight_plan_agreement": preflight_plan_agreement,
            "preflight_port_cgroups": preflight_port_cgroups,
            "preflight_port_conflicts": preflight_port_conflicts,
        }
