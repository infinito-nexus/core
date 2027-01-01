from __future__ import annotations

from typing import TYPE_CHECKING, Any

from utils.kubernetes.model import MANAGED_LABEL, MANAGER

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping, Sequence

REACHED_BY = ("InternalIP", "ExternalIP")
NAME_SECONDS = 1


def answers(server: Mapping[str, Any]) -> bool:
    return any(
        entry["type"] == "Ready" and entry["status"] == "True"
        for entry in server["status"].get("conditions") or ()
    )


def lost_servers(items: Sequence[Mapping[str, Any]]) -> list[str]:
    """
    Args:
        items: objects as the cluster lists them, the servers among them.

    Returns:
        The names of the servers that do not answer.
    """
    return sorted(
        item["metadata"]["name"]
        for item in items
        if item["kind"] == "Node" and not answers(item)
    )


def unheard_servers(
    items: Sequence[Mapping[str, Any]], names: Collection[str]
) -> list[str]:
    """
    Args:
        items: objects as the cluster lists them, the servers among them.
        names: names of servers of the inventory.

    Returns:
        Those the cluster does not hear or does not have.
    """
    heard = {
        item["metadata"]["name"]
        for item in items
        if item["kind"] == "Node" and answers(item)
    }
    return sorted(set(names) - heard)


def server_addresses(
    items: Sequence[Mapping[str, Any]], names: Collection[str]
) -> list[dict[str, Any]]:
    """
    Args:
        items: objects as the cluster lists them, the servers among them.
        names: names of servers of the inventory.

    Returns:
        Per server its ``name`` and the addresses ``ipv4`` and ``ipv6`` the
        cluster knows of it, none for one that was removed from the cluster.
    """
    known = {
        item["metadata"]["name"]: [
            entry["address"]
            for entry in item["status"]["addresses"]
            if entry["type"] in REACHED_BY
        ]
        for item in items
        if item["kind"] == "Node"
    }
    return [
        {
            "name": name,
            "ipv4": [entry for entry in known.get(name, ()) if ":" not in entry],
            "ipv6": [entry for entry in known.get(name, ()) if ":" in entry],
        }
        for name in sorted(names)
    ]


def closed_before(items: Sequence[Mapping[str, Any]]) -> list[str]:
    """
    Args:
        items: objects as the cluster lists them, the network rules among them.

    Returns:
        The ranges that earlier deploys took out of the internet of an app. A
        lost server may have addresses there that the cluster does not name.
    """
    return sorted(
        {
            closed
            for item in items
            if item["kind"] == "NetworkPolicy"
            and item["metadata"].get("labels", {}).get(MANAGED_LABEL) == MANAGER
            for rule in item["spec"].get("egress") or ()
            for peer in rule.get("to") or ()
            for closed in peer.get("ipBlock", {}).get("except") or ()
        }
    )


def asks_names() -> dict[str, Any]:
    """
    Returns:
        How a pod asks for names. A copy of the name service on a lost server
        never answers, and a repeated question goes to the same copy again. So the
        pod gives a question up early, and its next one may reach another copy.
    """
    return {"options": [{"name": "timeout", "value": str(NAME_SECONDS)}]}


def tolerations(seconds: int) -> list[dict[str, Any]]:
    """
    Args:
        seconds: how long a pod stays on a server that is silent.

    Returns:
        The tolerations that say so.
    """
    return [
        {
            "key": f"node.kubernetes.io/{state}",
            "operator": "Exists",
            "effect": "NoExecute",
            "tolerationSeconds": int(seconds),
        }
        for state in ("not-ready", "unreachable")
    ]
