"""The NetworkPolicies of a role: closed, then open for whom the registry names.

A network is the namespace of the role that provides it. A caller is named by
the namespace it runs in, which Kubernetes itself writes into
``kubernetes.io/metadata.name``. A label a role could give itself opens nothing.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from functools import partial
from ipaddress import collapse_addresses, ip_network
from typing import TYPE_CHECKING, Any

from utils.kubernetes.cluster import NAMESPACE_LABEL
from utils.kubernetes.errors import RenderError
from utils.kubernetes.model import (
    MANAGED_LABEL,
    MANAGER,
    ROLE_LABEL,
    SERVICE_LABEL,
    dns_label,
)
from utils.networks.kubernetes import CONSUMERS

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Sequence

    from utils.networks.metrics import Reader

CALLER = "x-caller"
_WEB = [
    {"port": 80, "protocol": "TCP"},
    {"port": 443, "protocol": "TCP"},
    {"port": 443, "protocol": "UDP"},
]
_ANYWHERE = {4: "0.0.0.0/0", 6: "::/0"}
_LINK_LOCAL = ("169.254.0.0/16", "fe80::/10")
_ROLES = {"to": [{"namespaceSelector": {"matchLabels": {MANAGED_LABEL: MANAGER}}}]}


@dataclass(frozen=True)
class Attached:
    """One service, as its neighbours in the cluster see it.

    Attributes:
        networks: the roles whose network it joins, its own role included when
            it lies on the network that role shares.
        ports: the ports it declares, as ``(port, protocol)``.
        proxied: those among them the entry point forwards to.
        public: those among them that are open to everyone.
        ends: whether it runs to completion and serves nobody.
    """

    networks: frozenset[str]
    ports: tuple[tuple[int, str], ...] = ()
    proxied: tuple[tuple[int, str], ...] = ()
    public: tuple[tuple[int, str], ...] = ()
    ends: bool = False


def _in(key: str, values: Iterable[str]) -> dict[str, Any]:
    return {
        "matchExpressions": [{"key": key, "operator": "In", "values": sorted(values)}]
    }


def namespaces(names: Iterable[str]) -> dict[str, Any]:
    """
    Args:
        names: the namespaces.

    Returns:
        Every pod in them, as the peer of a rule.
    """
    return {"namespaceSelector": _in(NAMESPACE_LABEL, names)}


def addresses(ranges: Iterable[str]) -> list[dict[str, Any]]:
    """
    Args:
        ranges: addresses and ranges.

    Returns:
        Each range they make up, as a peer of a rule. Link-local addresses are
        left out: no packet from another server carries one, and every pod that
        starts gives its server a new one.
    """
    found = [net for item in ranges if not (net := ip_network(item)).is_link_local]
    return [
        {"ipBlock": {"cidr": str(item)}}
        for version in _ANYWHERE
        for item in collapse_addresses(
            item for item in found if item.version == version
        )
    ]


def role_policy(
    role: str, name: str, pods: Mapping[str, Any], **rules: Any
) -> dict[str, Any]:
    """
    Args:
        role: the role id, which is also the namespace.
        name: the name of the policy.
        pods: the selector of the pods it is about.
        rules: the remaining fields of its ``spec``.

    Returns:
        One NetworkPolicy of the role.
    """
    return {
        "apiVersion": "networking.k8s.io/v1",
        "kind": "NetworkPolicy",
        "metadata": {
            "name": name,
            "namespace": role,
            "labels": {ROLE_LABEL: role, MANAGED_LABEL: MANAGER},
        },
        "spec": {"podSelector": dict(pods), **rules},
    }


def entry_rule(entry: str) -> dict[str, Any]:
    """
    Args:
        entry: the role of the entry point.

    Returns:
        The egress rule that opens the entry point to every role.
    """
    return {"to": [namespaces([entry])], "ports": _WEB}


def _internet(closed_ranges: Iterable[str]) -> dict[str, Any]:
    closed = [ip_network(item) for item in (*closed_ranges, *_LINK_LOCAL)]
    return {
        "to": [
            {
                "ipBlock": {
                    "cidr": anywhere,
                    "except": [
                        str(item)
                        for item in collapse_addresses(
                            item for item in closed if item.version == version
                        )
                    ],
                }
            }
            for version, anywhere in _ANYWHERE.items()
        ]
    }


def _called_port(
    role: str, name: str, port: Any, exposed: Iterable[Any]
) -> tuple[int, str]:
    number, _, protocol = str(port).partition("/")
    if not number.isdigit() or str(port) not in map(str, exposed):
        raise RenderError(
            f"{role}: {name!r}: {CALLER}: {port!r} is no single port that expose names"
        )
    return int(number), (protocol or "tcp").upper()


def close_ports(role: str, model: Mapping[str, Any]) -> None:
    """Close each port with one caller to the other roles on the network.

    Args:
        role: the role id.
        model: its merged Compose document, changed in place. ``x-caller`` of a
            service names the one role that calls a port, as ``port: role`` with
            the port written as in ``expose``. The mark is taken out, and every
            consumer of the network the role shares gets the ports that are closed
            to it. Without this step the renderer refuses the mark.

    Raises:
        RenderError: a mark names no single port of ``expose``.
    """
    network = (model.get("networks") or {}).get(role) or {}
    closed: dict[str, set[tuple[str, tuple[int, str]]]] = {
        name: set() for name in network.get(CONSUMERS) or ()
    }
    for name, service in model["services"].items():
        for port, caller in (service.pop(CALLER, None) or {}).items():
            called = _called_port(role, name, port, service.get("expose") or ())
            key = (dns_label(name, role), called)
            for consumer in closed.keys() - {caller}:
                closed[consumer].add(key)
    if closed:
        network[CONSUMERS] = closed


def _openings(
    name: str,
    ports: Iterable[tuple[int, str]],
    closed: Mapping[str, Collection[tuple[str, tuple[int, str]]]],
) -> list[tuple[dict[str, Any], tuple[tuple[int, str], ...]]]:
    reached: dict[tuple[tuple[int, str], ...], list[str]] = {}
    for consumer, shut in closed.items():
        found = tuple(port for port in ports if (name, port) not in shut)
        reached.setdefault(found, []).append(consumer)
    return [({"from": [namespaces(names)]}, found) for found, names in reached.items()]


def network_policies(
    role: str,
    services: Mapping[str, Attached],
    consumers: Sequence[str] | Mapping[str, Collection[tuple[str, tuple[int, str]]]],
    entry: str,
    closed_ranges: Sequence[str],
    dns_rule: Mapping[str, Any],
    reader: Reader | None = None,
) -> list[dict[str, Any]]:
    """
    Args:
        role: the role id, which is also the namespace.
        services: the services of the role by their label.
        consumers: the roles that use the network the role shares, each with the
            ports that are closed to it when :func:`close_ports` named some.
        entry: the role of the entry point.
        closed_ranges: the addresses of the servers and the ranges of pods and
            Services, which "the internet" does not include.
        dns_rule: who answers for names, as one egress rule.
        reader: the role that reads one port of this one, with the service by
            its label.

    Returns:
        One policy that closes every pod of the namespace except towards each
        other, DNS, the entry point and the internet, one per network of another
        role for the services that join it, and one per service that somebody
        outside may reach. The entry point may call every role; what it reaches
        there is up to the policies of that role.

    Raises:
        RenderError: other roles use the network, and a service on it that runs
            on declares no port; or the reader reads a port its service does not
            declare.
    """

    policy = partial(role_policy, role)
    own = [{"podSelector": {}}]
    result = [
        policy(
            "closed",
            {},
            policyTypes=["Ingress", "Egress"],
            ingress=[{"from": own}],
            egress=[
                {"to": own},
                dict(dns_rule),
                entry_rule(entry),
                _internet(closed_ranges),
                *([_ROLES] if role == entry else ()),
            ],
        )
    ]
    joined = {network for item in services.values() for network in item.networks}
    for provider in sorted(joined - {role, entry}):
        users = [name for name, item in services.items() if provider in item.networks]
        result.append(
            policy(
                f"uses-{provider}",
                _in(SERVICE_LABEL, users),
                policyTypes=["Egress"],
                egress=[{"to": [namespaces([provider])]}],
            )
        )
    shared = {
        name: item.ports
        for name, item in services.items()
        if consumers and role in item.networks and not item.ends
    }
    silent = [name for name, ports in sorted(shared.items()) if not ports]
    if silent or (consumers and not shared):
        lacking = (
            f"these services on it declare no port: {', '.join(silent)}"
            if silent
            else "no service on it declares a port"
        )
        raise RenderError(f"{role}: {', '.join(consumers)} use its network, {lacking}")
    closed = (
        consumers if isinstance(consumers, Mapping) else dict.fromkeys(consumers, ())
    )
    read: dict[str, tuple[tuple[int, str], ...]] = {}
    if reader:
        port = (reader.port, "TCP")
        if port not in services.get(reader.service, Attached(frozenset())).ports:
            raise RenderError(
                f"{role}: {reader.role} reads port {reader.port} of "
                f"{reader.service!r}, and the service does not declare it"
            )
        read[reader.service] = (port,)
    for name, item in sorted(services.items()):
        rules = [
            {
                **source,
                "ports": [
                    {"port": port, "protocol": protocol} for port, protocol in ports
                ],
            }
            for source, ports in (
                *_openings(name, shared.get(name, ()), closed),
                (
                    {"from": [namespaces([reader.role] if reader else ())]},
                    read.get(name),
                ),
                ({"from": [namespaces([entry])]}, item.proxied),
                ({}, item.public),
            )
            if ports
        ]
        if rules:
            result.append(
                policy(
                    f"opens-{name}",
                    _in(SERVICE_LABEL, [name]),
                    policyTypes=["Ingress"],
                    ingress=rules,
                )
            )
    return result
