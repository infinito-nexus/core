"""The NetworkPolicies of a role: closed, then open for whom the registry names.

A network is the namespace of the role that provides it. A caller is named by
the namespace it runs in, which Kubernetes itself writes into
``kubernetes.io/metadata.name``. A label a role could give itself opens nothing.
"""

from __future__ import annotations

from dataclasses import dataclass
from ipaddress import collapse_addresses, ip_network
from typing import TYPE_CHECKING, Any

from utils.kubernetes.errors import RenderError
from utils.kubernetes.model import MANAGED_LABEL, MANAGER, ROLE_LABEL, SERVICE_LABEL

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence

NAMESPACE_LABEL = "kubernetes.io/metadata.name"
_DNS = {
    "to": [
        {
            "namespaceSelector": {"matchLabels": {NAMESPACE_LABEL: "kube-system"}},
            "podSelector": {"matchLabels": {"k8s-app": "kube-dns"}},
        }
    ],
    "ports": [{"port": 53, "protocol": "UDP"}, {"port": 53, "protocol": "TCP"}],
}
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
    """

    networks: frozenset[str]
    ports: tuple[tuple[int, str], ...] = ()
    proxied: tuple[tuple[int, str], ...] = ()
    public: tuple[tuple[int, str], ...] = ()


def _in(key: str, values: Iterable[str]) -> dict[str, Any]:
    return {
        "matchExpressions": [{"key": key, "operator": "In", "values": sorted(values)}]
    }


def _namespaces(names: Iterable[str]) -> dict[str, Any]:
    return {"namespaceSelector": _in(NAMESPACE_LABEL, names)}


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


def network_policies(
    role: str,
    services: Mapping[str, Attached],
    consumers: Sequence[str],
    entry: str,
    closed_ranges: Sequence[str],
) -> list[dict[str, Any]]:
    """
    Args:
        role: the role id, which is also the namespace.
        services: the services of the role by their label.
        consumers: the roles that use the network the role shares.
        entry: the role of the entry point.
        closed_ranges: the addresses of the servers and the ranges of pods and
            Services, which "the internet" does not include.

    Returns:
        One policy that closes every pod of the namespace except towards each
        other, DNS, the entry point and the internet, one per network of another
        role for the services that join it, and one per service that somebody
        outside may reach. The entry point may call every role; what it reaches
        there is up to the policies of that role.

    Raises:
        RenderError: other roles use the network, and no service on it declares
            a port.
    """

    def policy(name: str, pods: dict[str, Any], **rules: Any) -> dict[str, Any]:
        return {
            "apiVersion": "networking.k8s.io/v1",
            "kind": "NetworkPolicy",
            "metadata": {
                "name": name,
                "namespace": role,
                "labels": {ROLE_LABEL: role, MANAGED_LABEL: MANAGER},
            },
            "spec": {"podSelector": pods, **rules},
        }

    own = [{"podSelector": {}}]
    result = [
        policy(
            "closed",
            {},
            policyTypes=["Ingress", "Egress"],
            ingress=[{"from": own}],
            egress=[
                {"to": own},
                _DNS,
                {"to": [_namespaces([entry])], "ports": _WEB},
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
                egress=[{"to": [_namespaces([provider])]}],
            )
        )
    shared = {
        name: item.ports
        for name, item in services.items()
        if consumers and role in item.networks and item.ports
    }
    if consumers and not shared:
        raise RenderError(
            f"{role}: {', '.join(consumers)} use its network, and no service on it "
            "declares a port"
        )
    for name, item in sorted(services.items()):
        rules = [
            {
                **source,
                "ports": [
                    {"port": port, "protocol": protocol} for port, protocol in ports
                ],
            }
            for source, ports in (
                ({"from": [_namespaces(consumers)]}, shared.get(name)),
                ({"from": [_namespaces([entry])]}, item.proxied),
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
