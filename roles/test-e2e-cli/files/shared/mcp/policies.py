"""Print the namespaces one service of a role may call, one per line.

Args:
    argv: the service as ``<role>/<service>``, the ranges of the pods, the
        Services and the servers of the cluster, separated by commas, and the
        egress rules every role is given, as a JSON list.

Input:
    The NetworkPolicies of the namespace, as ``kubectl get --output json``
    prints them.
"""

from __future__ import annotations

import json
import sys
from ipaddress import IPv4Network, IPv6Network, ip_network
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Iterator, Sequence

    Network = IPv4Network | IPv6Network

SERVICE_LABEL = "app.kubernetes.io/name"
NAMESPACE_LABEL = "kubernetes.io/metadata.name"
ANY = "*"
LINK_LOCAL = ("169.254.0.0/16", "fe80::/10")


def admitted(selector: dict[str, Any], label: str) -> set[str]:
    """
    Args:
        selector: a label selector.
        label: the label to read.

    Returns:
        The values of the label it admits; ``*`` when it names none.
    """
    found = {selector.get("matchLabels", {}).get(label)} - {None}
    for item in selector.get("matchExpressions", []):
        if item["key"] == label and item["operator"] == "In":
            found |= set(item["values"])
    return found or {ANY}


def without(whole: Network, taken: Network) -> list[Network]:
    """
    Args:
        whole: a range.
        taken: the range to take out of it.

    Returns:
        The ranges that are left.
    """
    if not whole.overlaps(taken):
        return [whole]
    if whole.subnet_of(taken):
        return []
    return list(whole.address_exclude(taken))


def enters(block: dict[str, Any], cluster: Sequence[Network]) -> bool:
    """
    Args:
        block: the ``ipBlock`` of a peer.
        cluster: the ranges of the cluster.

    Returns:
        Whether it holds an address of the cluster that it does not except.
    """
    opened = ip_network(block["cidr"], strict=False)
    left = [
        max(opened, inside, key=lambda item: item.prefixlen)
        for inside in cluster
        if opened.overlaps(inside)
    ]
    for excepted in block.get("except", []):
        taken = ip_network(excepted, strict=False)
        left = [part for whole in left for part in without(whole, taken)]
    return bool(left)


def ports(rule: dict[str, Any]) -> set[tuple[Any, Any, str]]:
    """
    Args:
        rule: one egress rule of a policy.

    Returns:
        Each port it opens with the end of its range and its protocol, and
        nothing when it opens all of them.
    """
    return {
        (item.get("port"), item.get("endPort"), item.get("protocol", "TCP"))
        for item in rule.get("ports", [])
    }


def namespaces(peers: list[dict[str, Any]]) -> set[str]:
    """
    Args:
        peers: the peers of a rule.

    Returns:
        The namespaces they name, ``*`` for all of them.
    """
    return {
        name
        for peer in peers
        if "namespaceSelector" in peer
        for name in admitted(peer["namespaceSelector"], NAMESPACE_LABEL)
    }


def reached(
    rule: dict[str, Any],
    role: str,
    cluster: Sequence[Network],
    declared: list[dict[str, Any]],
) -> Iterator[str]:
    """
    Args:
        rule: one egress rule of a policy.
        role: the namespace of the policy.
        cluster: the ranges of the cluster.
        declared: the egress rules every role is given.

    Yields:
        Every namespace it opens, ``*`` for all of them, one of a declared rule
        with ``:undeclared`` behind it when peer or ports are others, and every
        range that enters the cluster.
    """
    given = [
        peer for item in declared if ports(item) == ports(rule) for peer in item["to"]
    ]
    guarded = namespaces([peer for item in declared for peer in item["to"]]) - {role}
    for peer in rule.get("to") or [{"namespaceSelector": {}}]:
        if "namespaceSelector" in peer:
            opened = namespaces([peer])
            strange = guarded if peer not in given else set()
            yield from opened - strange
            yield from (f"{name}:undeclared" for name in opened & strange)
        elif "podSelector" in peer:
            yield role
        elif peer not in given and enters(peer["ipBlock"], cluster):
            yield peer["ipBlock"]["cidr"]


def main() -> None:
    role, _, service = sys.argv[1].partition("/")
    cluster = [ip_network(item) for item in (*sys.argv[2].split(","), *LINK_LOCAL)]
    declared = json.loads(sys.argv[3])
    networks = {role}
    is_closed = False
    for policy in json.load(sys.stdin)["items"]:
        spec = policy["spec"]
        if "Egress" not in spec["policyTypes"]:
            continue
        is_closed |= not spec["podSelector"]
        if admitted(spec["podSelector"], SERVICE_LABEL) & {service, ANY}:
            for rule in spec.get("egress", []):
                networks.update(reached(rule, role, cluster, declared))
    if not is_closed:
        networks.add(ANY)
    print("\n".join(sorted(networks)))


if __name__ == "__main__":
    main()
