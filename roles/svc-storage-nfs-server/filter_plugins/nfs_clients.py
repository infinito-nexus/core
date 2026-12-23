from __future__ import annotations

import ipaddress
from typing import TYPE_CHECKING, Any

from ansible.errors import AnsibleFilterError

if TYPE_CHECKING:
    from collections.abc import Iterable

SETTING = "SVC_STORAGE_NFS_SERVER_STATE_ALLOWED_CIDRS"
EXAMPLE = (
    "write the address of the host that mounts, such as 203.0.113.7, or its "
    "network, such as 203.0.113.0/24"
)


def _extra_client(entry: Any) -> str:
    text = str(entry).strip()
    if text == "*":
        raise AnsibleFilterError(
            f"nfs_clients: {SETTING} entry {text!r} names every host; {EXAMPLE}"
        )
    try:
        network = ipaddress.ip_network(text, strict=True)
    except ValueError as exc:
        raise AnsibleFilterError(
            f"nfs_clients: {SETTING} entry {text!r} is not an address or a "
            f"network ({exc}); {EXAMPLE}"
        ) from exc
    if network.prefixlen == 0:
        raise AnsibleFilterError(
            f"nfs_clients: {SETTING} entry {text!r} names every host; {EXAMPLE}"
        )
    if network.prefixlen == network.max_prefixlen:
        return str(network.network_address)
    return str(network)


def nfs_clients(nodes: Iterable[str], extra: Any) -> list[str]:
    """
    Args:
        nodes: the address each storage node reaches the server from.
        extra: the value of ``SVC_STORAGE_NFS_SERVER_STATE_ALLOWED_CIDRS``, a
            list of IPv4 or IPv6 addresses and CIDR blocks.

    Returns:
        The clients an NFS export names, nodes first, without duplicates.

    Raises:
        AnsibleFilterError: a node address is no address, ``extra`` is not a
            list, or one of its entries names every host, is neither an address
            nor a CIDR block, or is a CIDR block with host bits.
    """
    if not isinstance(extra, (list, tuple)):
        raise AnsibleFilterError(
            f"nfs_clients: {SETTING} must be a list of addresses or networks, "
            f"got {extra!r}"
        )
    try:
        clients = [str(ipaddress.ip_address(str(node).strip())) for node in nodes]
    except ValueError as exc:
        raise AnsibleFilterError(f"nfs_clients: storage node: {exc}") from exc
    return list(dict.fromkeys(clients + [_extra_client(entry) for entry in extra]))


def nfs_admits(clients: Iterable[str], address: str) -> bool:
    """
    Args:
        clients: addresses and CIDR blocks, as ``nfs_clients`` returns them.
        address: the address a host reaches the server from.

    Returns:
        Whether one of the clients covers the address.
    """
    source = ipaddress.ip_address(str(address).strip())
    return any(source in ipaddress.ip_network(client) for client in clients)


class FilterModule:
    def filters(self) -> dict[str, Any]:
        return {"nfs_clients": nfs_clients, "nfs_admits": nfs_admits}
