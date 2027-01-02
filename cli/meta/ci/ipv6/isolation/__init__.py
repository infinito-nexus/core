"""Whether another host reaches a dual-stack container over its ULA through an injected route.

An attacker container joins the outer network of the infinito container,
routes the /64 of every dual-stack network of the inner Docker via the
infinito container's IPv6 address on it, and connects to every container's
ULA on its lowest TCP port that has no IPv6 publish. Every connect must fail.

Two controls make that failure mean the infinito container refuses to forward
the connect: the infinito container itself reaches the same address and port,
and the attacker reaches the network's gateway, an address of the infinito
container, through the same route. There an accepted connect counts as much as
a refused one, because either answer comes from the infinito container.

CLI: ``python -m cli.meta.ci.ipv6.isolation --container <infinito container>``.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from ipaddress import IPv6Address, IPv6Network, ip_address
from typing import TYPE_CHECKING

from cli.meta.ci.ipv6 import reachability
from cli.meta.ci.ipv6.listeners import parse
from cli.meta.ci.ipv6.reachability import checked

if TYPE_CHECKING:
    from cli.meta.ci.ipv6.listeners import Listener
    from cli.meta.ci.ipv6.reachability import Runner

OK = "ok"
REFUSED = ConnectionRefusedError.__name__
CLOSED_PORT = 1
CONNECT = (
    "import socket, sys\n"
    "pairs = sys.argv[1:]\n"
    "for host, port in zip(pairs[::2], pairs[1::2]):\n"
    "    try:\n"
    "        socket.create_connection((host, int(port)), timeout=5).close()\n"
    "        print('ok')\n"
    "    except OSError as exc:\n"
    "        print(type(exc).__name__)\n"
)


@dataclass(frozen=True)
class Target:
    """A container port the attacker must not reach.

    Args:
        network: the dual-stack network of the inner Docker.
        subnet6: the network's IPv6 subnet, which the attacker routes.
        gateway: the network's IPv6 gateway, an address of the infinito
            container.
        container: the container name.
        address: the container's ULA on the network.
        port: the lowest TCP port the container serves to IPv6 clients
            without an IPv6 publish.
    """

    network: str
    subnet6: IPv6Network
    gateway: IPv6Address
    container: str
    address: IPv6Address
    port: int


@dataclass(frozen=True)
class Attempt:
    """The attack on one target and its two controls.

    Args:
        target: what the attacker probed.
        local: the outcome of the infinito container's own connect to the
            target, ``ok`` or the exception name.
        gateway: the outcome of the attacker's connect to the target
            network's gateway.
        control_port: the port of that gateway connect.
        attack: the outcome of the attacker's connect to the target.
    """

    target: Target
    local: str
    gateway: str
    control_port: int
    attack: str

    @property
    def failure(self) -> str:
        """Why the attempt proves no isolation, empty when it does."""
        if self.local != OK:
            return f"the infinito container does not reach it ({self.local})"
        if self.gateway not in (OK, REFUSED):
            return f"the injected route does not reach the gateway ({self.gateway})"
        if self.attack == OK:
            return "reached over the injected route"
        return ""


def _published_on_ipv6(ports: dict) -> set[int]:
    found = set()
    for key, bindings in ports.items():
        number, _, protocol = key.partition("/")
        if protocol != "tcp":
            continue
        for binding in bindings or []:
            host = binding["HostIp"]
            if not host or ip_address(host).version == 6:
                found.add(int(number))
    return found


def targets(runner: Runner, container: str) -> list[Target]:
    """The container ports of the dual-stack networks without an IPv6 publish.

    Args:
        runner: runs a command, :func:`reachability.run` outside tests.
        container: the infinito container that holds the inner Docker.

    Returns:
        One target per container and dual-stack network, on the lowest port
        it serves to IPv6 clients that no IPv6 host address publishes; a
        container without one is left out.
    """
    found = reachability.targets(runner, container)
    if not found:
        return []
    names = sorted({item.container for item in found})
    inspected = {
        item["Name"].lstrip("/"): item["NetworkSettings"]
        for item in json.loads(
            checked(runner, ["docker", "exec", container, "docker", "inspect", *names])
        )
    }
    result = []
    for item in found:
        settings = inspected[item.container]
        published = _published_on_ipv6(settings["Ports"] or {})
        ports = [port for port in item.ports if port not in published]
        if not ports:
            continue
        network = settings["Networks"][item.network]
        if not network["IPv6Gateway"]:
            raise RuntimeError(f"network {item.network} has no IPv6 gateway")
        result.append(
            Target(
                item.network,
                item.subnet6,
                ip_address(network["IPv6Gateway"]),
                item.container,
                ip_address(network["GlobalIPv6Address"]),
                ports[0],
            )
        )
    return result


def uplink_network(runner: Runner, container: str) -> tuple[str, dict]:
    """The outer network of the infinito container and its settings on it.

    Args:
        runner: runs a command, :func:`reachability.run` outside tests.
        container: the infinito container.

    Returns:
        The first network by name on which the container has an IPv6 address,
        and the container's ``NetworkSettings.Networks`` entry for it.

    Raises:
        RuntimeError: the container has no IPv6 address on any network.
    """
    item = json.loads(checked(runner, ["docker", "inspect", container]))[0]
    for name, network in sorted(item["NetworkSettings"]["Networks"].items()):
        if network["GlobalIPv6Address"]:
            return name, network
    raise RuntimeError(f"{container} has no IPv6 address on any network")


def uplink(runner: Runner, container: str) -> tuple[str, IPv6Address]:
    """The outer network of the infinito container and its IPv6 address on it.

    Args:
        runner: runs a command, :func:`reachability.run` outside tests.
        container: the infinito container.

    Raises:
        RuntimeError: the container has no IPv6 address on any network.
    """
    name, network = uplink_network(runner, container)
    return name, ip_address(network["GlobalIPv6Address"])


def sockets(runner: Runner, container: str, table: str) -> list[Listener]:
    """The listening sockets of one socket table of the infinito container.

    Args:
        runner: runs a command, :func:`reachability.run` outside tests.
        container: the infinito container.
        table: ``tcp``, ``tcp6``, ``udp`` or ``udp6``.
    """
    rows = [
        f"{container} {table} {line}"
        for line in checked(
            runner, ["docker", "exec", container, "cat", f"/proc/net/{table}"]
        ).splitlines()
    ]
    return parse(rows)[1]


def control_port(runner: Runner, container: str) -> int:
    """The TCP port of the infinito container the attacker's control connects to.

    Args:
        runner: runs a command, :func:`reachability.run` outside tests.
        container: the infinito container.

    Returns:
        The lowest port a socket listens on at ``::``, :data:`CLOSED_PORT`
        when no socket does.
    """
    ports = [
        item.port
        for item in sockets(runner, container, "tcp6")
        if item.address == IPv6Address(0)
    ]
    return min(ports, default=CLOSED_PORT)


def _outcomes(
    runner: Runner, argv: list[str], pairs: list[tuple[IPv6Address, int]]
) -> list[str]:
    lines = checked(
        runner, [*argv, *(str(value) for pair in pairs for value in pair)]
    ).split()
    if len(lines) != len(pairs):
        raise RuntimeError(f"{len(pairs)} connects printed {len(lines)} outcomes")
    return lines


def probe(
    runner: Runner, container: str, found: list[Target], client: str
) -> list[Attempt]:
    """Attack every target over an injected route and run both controls.

    Args:
        runner: runs a command, :func:`reachability.run` outside tests.
        container: the infinito container that holds the inner Docker.
        found: what :func:`targets` returned.
        client: the image of the attacker and the local control, a Python
            with ``ip`` and ``sh``.
    """
    if not found:
        return []
    network, via = uplink(runner, container)
    port = control_port(runner, container)
    local = _outcomes(
        runner,
        [
            "docker",
            "exec",
            container,
            "docker",
            "run",
            "--rm",
            "--network",
            "host",
            client,
            "python",
            "-c",
            CONNECT,
        ],
        [(item.address, item.port) for item in found],
    )
    routes = [
        f"ip -6 route add {subnet} via {via}"
        for subnet in sorted({item.subnet6 for item in found})
    ]
    remote = _outcomes(
        runner,
        [
            "docker",
            "run",
            "--rm",
            "--network",
            network,
            "--cap-add",
            "NET_ADMIN",
            client,
            "sh",
            "-c",
            " && ".join([*routes, 'exec python -c "$0" "$@"']),
            CONNECT,
        ],
        [
            pair
            for item in found
            for pair in ((item.gateway, port), (item.address, item.port))
        ],
    )
    return [
        Attempt(item, local[index], remote[2 * index], port, remote[2 * index + 1])
        for index, item in enumerate(found)
    ]
