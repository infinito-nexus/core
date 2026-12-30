"""Filters that read the host probes of the constructor pre-flight."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ansible.errors import AnsibleFilterError

from utils.preflight.host import disk_usage_errors
from utils.preflight.networks import attached_strangers, service_strangers
from utils.preflight.ownership import parse_labelled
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
            looped over the ``recreatable`` and the ``stacks`` entries of
            ``lookup('network_ownership', ...)``, each with that entry as
            ``item``.
    """
    return [
        error
        for network, members in _network_members(probes)
        for error in attached_strangers(
            network["name"],
            network.get("owners", ()),
            members,
            stack=network.get("stack", ""),
        )
    ]


def preflight_service_strangers(
    probe: Mapping[str, Any], stacks: Sequence[Mapping[str, str]]
) -> list[str]:
    """Every service that keeps the network of a removed stack in use.

    Args:
        probe: the registered result of ``container service inspect <every id>``
            in the ``<name>\\t<stack namespace>\\t<network> <network> ...``
            format; skipped on a host that is not the stack host.
        stacks: the ``stacks`` of ``lookup('network_ownership', ...)``.
    """
    if probe.get("skipped"):
        return []
    services = []
    for line in str(probe["stdout"]).splitlines():
        fields = line.split("\t")
        if len(fields) != 3:
            raise AnsibleFilterError(
                f"preflight_service_strangers: unparsable service: {line!r}"
            )
        services.append((fields[0], fields[1], fields[2].split()))
    return service_strangers(stacks, services)


class FilterModule:
    def filters(self) -> dict[str, Any]:
        return {
            "preflight_disk_usage": preflight_disk_usage,
            "preflight_network_strangers": preflight_network_strangers,
            "preflight_port_cgroups": preflight_port_cgroups,
            "preflight_port_conflicts": preflight_port_conflicts,
            "preflight_service_strangers": preflight_service_strangers,
        }
