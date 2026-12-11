"""Find the sockets a dual-stack container serves to IPv4 clients and refuses to IPv6 ones.

Reads ``<container> <table> <line>`` rows, one per line of
``/proc/<pid>/net/{tcp,tcp6,udp,udp6}`` of every container with an IPv6
address, as ``ipv6_listeners`` in ``scripts/tests/deploy/utils/ipv6.sh`` prints them. A
listening IPv4 socket needs an IPv6 socket on the same protocol and port,
because a glibc client tries the ULA of a dual-stack name first.

Loopback sockets are left out: no other container reaches them. UDP sockets
on Linux's default ephemeral ports 32768-60999 are client sockets, not
listeners.

CLI: ``python -m cli.meta.ci.ipv6.listeners < rows``.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from ipaddress import IPv4Address, IPv6Address
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable

TCP_LISTEN = "0A"
UDP_UNCONNECTED = "07"
EPHEMERAL_PORTS = range(32768, 61000)
TABLES = {"tcp": "tcp", "tcp6": "tcp", "udp": "udp", "udp6": "udp"}


@dataclass(frozen=True)
class Listener:
    """One listening socket.

    Args:
        container: the container name.
        protocol: ``tcp`` or ``udp``.
        address: the local address the socket is bound to.
        port: the local port.
    """

    container: str
    protocol: str
    address: IPv4Address | IPv6Address
    port: int

    def __str__(self) -> str:
        host = f"[{self.address}]" if self.address.version == 6 else str(self.address)
        return f"{self.protocol} {host}:{self.port}"


def _order(item: Listener) -> tuple[str, str, int, int, bytes]:
    return (
        item.container,
        item.protocol,
        item.port,
        item.address.version,
        item.address.packed,
    )


def _address(hex_text: str) -> IPv4Address | IPv6Address:
    words = [hex_text[i : i + 8] for i in range(0, len(hex_text), 8)]
    raw = b"".join(int(word, 16).to_bytes(4, sys.byteorder) for word in words)
    return IPv4Address(raw) if len(raw) == 4 else IPv6Address(raw)


def parse(rows: Iterable[str]) -> tuple[set[str], list[Listener]]:
    """Read the probe rows.

    Args:
        rows: the lines ``ipv6_listeners`` printed.

    Returns:
        The containers that were probed, and their listening sockets.

    Raises:
        ValueError: a row names a table other than tcp, tcp6, udp or udp6.
    """
    containers: set[str] = set()
    listeners: set[Listener] = set()
    for row in rows:
        fields = row.split()
        if len(fields) < 6:
            continue
        container, table = fields[0], fields[1]
        if table not in TABLES:
            raise ValueError(f"unknown socket table {table!r} in {row.strip()!r}")
        containers.add(container)
        if fields[2] == "sl":
            continue
        protocol = TABLES[table]
        local, state = fields[3], fields[5]
        if state != (TCP_LISTEN if protocol == "tcp" else UDP_UNCONNECTED):
            continue
        address_hex, port_hex = local.split(":")
        port = int(port_hex, 16)
        if protocol == "udp" and port in EPHEMERAL_PORTS:
            continue
        listeners.add(Listener(container, protocol, _address(address_hex), port))
    return containers, sorted(listeners, key=_order)


def serves_ipv6(address: IPv4Address | IPv6Address) -> bool:
    """Whether a socket bound to ``address`` accepts IPv6 clients of other containers.

    Args:
        address: the local address of a listening socket.
    """
    return (
        address.version == 6
        and not address.is_loopback
        and not address.is_link_local
        and address.ipv4_mapped is None
    )


def missing_twins(listeners: Iterable[Listener]) -> list[Listener]:
    """The IPv4 listeners without an IPv6 socket on the same protocol and port.

    Args:
        listeners: what :func:`parse` returned.

    Returns:
        The non-loopback IPv4 listeners whose container serves the port to
        no IPv6 client, sorted.
    """
    listeners = list(listeners)
    ipv6 = {
        (item.container, item.protocol, item.port)
        for item in listeners
        if serves_ipv6(item.address)
    }
    return sorted(
        (
            item
            for item in listeners
            if item.address.version == 4
            and not item.address.is_loopback
            and (item.container, item.protocol, item.port) not in ipv6
        ),
        key=_order,
    )
