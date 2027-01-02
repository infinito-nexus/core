"""Whether the infinito container serves on IPv6 only what it serves on IPv4.

A client container joins the outer network of the infinito container and
connects to every TCP port of its IPv4 and of its IPv6 address there. Every
port open on IPv6 must be open on IPv4, and no port of the local band may be
open on IPv6. On each address, a port that a socket of the infinito container
holds on every address of that family must show open, which proves the scan
reached it. Where no socket holds such a port, a refused connect proves it
instead. With ``--edge`` the container is a Swarm manager whose edge
publishes its ports in ``mode: host``, which no socket of the manager holds:
every port the edge declares public must then be open on both addresses, and
it proves the reach as such a socket does.

UDP has no handshake, and the kernel rate-limits the port-unreachable replies
that tell a closed UDP port from an open one, so the client probes only the
UDP ports that a socket of the infinito container holds or that a container of
the inner Docker publishes, a published range at both ends, paced below that
limit. A port refused on IPv4 must not be open on IPv6, and neither may any port
of the local band. A reply shows an open port. Silence shows one only where a
socket or a publish serves the port on IPv6, because a firewall that drops the
datagram is silent, too.

CLI: ``python -m cli.meta.ci.ipv6.portscan --container <infinito container>
--client <image> [--edge]``.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from ipaddress import IPv4Address, IPv6Address, ip_address
from pathlib import Path
from typing import TYPE_CHECKING

from cli.meta.ci.ipv6.isolation import sockets, uplink_network
from cli.meta.ci.ipv6.reachability import checked
from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.meta.port_bands import load_port_bands
from utils.roles.mapping import ROLE_FILE_META_SERVICES

if TYPE_CHECKING:
    from cli.meta.ci.ipv6.reachability import Runner

Address = IPv4Address | IPv6Address

ANSWERED = "answered"
REFUSED = "refused"
SILENT = "silent"
UDP_OPEN = (ANSWERED, SILENT)
UDP_ROUNDS = 2
TCP_SCAN = (
    "import asyncio, sys\n"
    "async def main(hosts):\n"
    "    pairs = iter([(host, port) for host in hosts for port in range(1, 65536)])\n"
    "    found = set()\n"
    "    async def worker():\n"
    "        for host, port in pairs:\n"
    "            try:\n"
    "                connecting = asyncio.open_connection(host, port)\n"
    "                _, writer = await asyncio.wait_for(connecting, 3)\n"
    "            except ConnectionRefusedError:\n"
    "                found.add((host, 'refused'))\n"
    "                continue\n"
    "            except OSError:\n"
    "                continue\n"
    "            writer.close()\n"
    "            found.add((host, port))\n"
    "    await asyncio.gather(*(worker() for _ in range(512)))\n"
    "    for host, answer in found:\n"
    "        print(host, answer)\n"
    "asyncio.run(main(sys.argv[1:]))\n"
)
UDP_PROBE = (
    "import select, socket, sys, time\n"
    "rounds, hosts, ports = int(sys.argv[1]), sys.argv[2:4], sys.argv[4:]\n"
    "for _ in range(rounds):\n"
    "    for port in ports:\n"
    "        started = time.monotonic()\n"
    "        pending = {}\n"
    "        for host in hosts:\n"
    "            family = socket.AF_INET6 if ':' in host else socket.AF_INET\n"
    "            sock = socket.socket(family, socket.SOCK_DGRAM)\n"
    "            sock.connect((host, int(port)))\n"
    "            sock.send(b'\\0')\n"
    "            pending[sock] = host\n"
    "        while pending:\n"
    "            left = started + 1.5 - time.monotonic()\n"
    "            ready = select.select(list(pending), [], [], max(left, 0))[0]\n"
    "            if not ready:\n"
    "                break\n"
    "            for sock in ready:\n"
    "                host = pending.pop(sock)\n"
    "                try:\n"
    "                    sock.recv(1)\n"
    "                    print(port, host, 'answered')\n"
    "                except ConnectionRefusedError:\n"
    "                    print(port, host, 'refused')\n"
    "                except OSError as exc:\n"
    "                    print(port, host, type(exc).__name__)\n"
    "                sock.close()\n"
    "        for sock, host in pending.items():\n"
    "            print(port, host, 'silent')\n"
    "            sock.close()\n"
    "        time.sleep(max(started + 1.1 - time.monotonic(), 0))\n"
)
_RANK = {ANSWERED: 0, REFUSED: 1, SILENT: 2}
EDGE_ROLE = "svc-prx-openresty"
EDGE_SERVICE = "openresty"


def edge_ports() -> frozenset[int]:
    """The TCP ports the edge declares public, ``ports.public`` of its service."""
    path = Path(PROJECT_ROOT) / "roles" / EDGE_ROLE / ROLE_FILE_META_SERVICES
    services = load_yaml_any(str(path))
    public = services[EDGE_SERVICE]["ports"]["public"]
    return frozenset(int(port) for port in public.values())


def local_band() -> frozenset[int]:
    """The ports of the ``local`` scope of ``PORT_BANDS`` that no ``public`` band holds."""
    bands = load_port_bands()

    def ports(scope: str) -> set[int]:
        return {
            port
            for band in bands[scope].values()
            for port in range(band["start"], band["end"] + 1)
        }

    return frozenset(ports("local") - ports("public"))


def _range_ends(bindings: dict[int, frozenset[str]]) -> set[int]:
    ends: set[int] = set()
    previous = None
    for port in sorted(bindings):
        if (
            previous is None
            or port != previous + 1
            or bindings[port] != bindings[previous]
        ):
            ends.add(port)
            if previous is not None:
                ends.add(previous)
        previous = port
    if previous is not None:
        ends.add(previous)
    return ends


def _published_udp(runner: Runner, container: str) -> dict[int, bool]:
    dockerd = ["docker", "exec", container, "sh", "-c", "command -v dockerd"]
    if runner(dockerd).returncode != 0:
        return {}
    names = checked(
        runner,
        ["docker", "exec", container, "docker", "ps", "--format", "{{.Names}}"],
    ).split()
    if not names:
        return {}
    found: dict[int, bool] = {}
    for item in json.loads(
        checked(runner, ["docker", "exec", container, "docker", "inspect", *names])
    ):
        hosts: dict[int, set[str]] = {}
        for key, bindings in (item["NetworkSettings"]["Ports"] or {}).items():
            if not key.endswith("/udp"):
                continue
            for binding in bindings or []:
                hosts.setdefault(int(binding["HostPort"]), set()).add(binding["HostIp"])
        for port in _range_ends(
            {port: frozenset(addresses) for port, addresses in hosts.items()}
        ):
            ipv6 = any(not host or ":" in host for host in hosts[port])
            found[port] = found.get(port, False) or ipv6
    return found


def udp_candidates(runner: Runner, container: str) -> dict[int, bool]:
    """The UDP ports the client probes.

    Args:
        runner: runs a command, :func:`reachability.run` outside tests.
        container: the infinito container that holds the inner Docker.

    Returns:
        Every port a UDP socket of the infinito container holds on an address
        that is neither loopback nor link-local, and both ends of every run of
        consecutive UDP host ports one container of the inner Docker publishes
        on the same host addresses, in ascending order. Each maps to whether
        one of them serves it on IPv6. A container without a ``dockerd``
        binary publishes none.
    """
    found = _published_udp(runner, container)
    for table in ("udp", "udp6"):
        for item in sockets(runner, container, table):
            if not (item.address.is_loopback or item.address.is_link_local):
                found[item.port] = found.get(item.port, False) or table == "udp6"
    return dict(sorted(found.items()))


def _client(network: str, client: str, script: str) -> list[str]:
    return [
        "docker",
        "run",
        "--rm",
        "--network",
        network,
        client,
        "python",
        "-c",
        script,
    ]


def scan_tcp(
    runner: Runner, network: str, addresses: tuple[Address, ...], client: str
) -> tuple[dict[Address, frozenset[int]], frozenset[Address]]:
    """Connect to every TCP port of every address.

    Args:
        runner: runs a command, :func:`reachability.run` outside tests.
        network: the outer network the client joins.
        addresses: the addresses of the infinito container on it.
        client: the image of the client, a Python with ``asyncio``.

    Returns:
        The open ports per address, and the addresses that refused a connect.
    """
    found: dict[Address, set[int]] = {address: set() for address in addresses}
    refused: set[Address] = set()
    output = checked(
        runner, [*_client(network, client, TCP_SCAN), *map(str, addresses)]
    )
    for line in output.splitlines():
        if line.strip():
            host, answer = line.split()
            if answer == REFUSED:
                refused.add(ip_address(host))
            else:
                found[ip_address(host)].add(int(answer))
    return (
        {address: frozenset(ports) for address, ports in found.items()},
        frozenset(refused),
    )


def _merged(states: list[str]) -> str:
    return min(states, key=lambda state: _RANK.get(state, len(_RANK)))


def probe_udp(
    runner: Runner,
    network: str,
    addresses: tuple[Address, ...],
    client: str,
    ports: list[int],
) -> dict[int, dict[Address, str]]:
    """Send a datagram to every port of every address, :data:`UDP_ROUNDS` times.

    Args:
        runner: runs a command, :func:`reachability.run` outside tests.
        network: the outer network the client joins.
        addresses: the addresses of the infinito container on it.
        client: the image of the client, a Python with ``select``.
        ports: the ports :func:`udp_candidates` returned.

    Returns:
        Per port and address ``answered`` when any round got a reply,
        else ``refused`` when any round got a port-unreachable, else
        ``silent`` when every round timed out, else the exception the
        client raised.

    Raises:
        RuntimeError: the client printed a state count other than
            :data:`UDP_ROUNDS` for a port and address.
    """
    if not ports:
        return {}
    seen: dict[tuple[int, Address], list[str]] = {}
    output = checked(
        runner,
        [
            *_client(network, client, UDP_PROBE),
            str(UDP_ROUNDS),
            *map(str, addresses),
            *map(str, ports),
        ],
    )
    for line in output.splitlines():
        if line.strip():
            port, host, state = line.split()
            seen.setdefault((int(port), ip_address(host)), []).append(state)
    result: dict[int, dict[Address, str]] = {}
    for port in ports:
        result[port] = {}
        for address in addresses:
            states = seen.get((port, address), [])
            if len(states) != UDP_ROUNDS:
                raise RuntimeError(
                    f"udp {port} on {address} printed {len(states)} of "
                    f"{UDP_ROUNDS} states"
                )
            result[port][address] = _merged(states)
    return result


@dataclass(frozen=True)
class Report:
    """What the scan of the infinito container found.

    Args:
        ipv4: the infinito container's IPv4 address on its outer network.
        ipv6: its IPv6 address there.
        tcp: the open TCP ports per address.
        refused: the addresses that refused a TCP connect.
        listening: per address, the TCP ports a socket of the infinito
            container holds on ``0.0.0.0`` for the IPv4 address and on ``::``
            for the IPv6 address.
        udp: per probed UDP port, its state per address.
        udp6: the probed UDP ports that a socket or a publish serves on IPv6.
        local: what :func:`local_band` returned.
        edge: what :func:`edge_ports` returned for a Swarm manager, empty
            otherwise.
    """

    ipv4: IPv4Address
    ipv6: IPv6Address
    tcp: dict[Address, frozenset[int]]
    refused: frozenset[Address]
    listening: dict[Address, frozenset[int]]
    udp: dict[int, dict[Address, str]]
    udp6: frozenset[int]
    local: frozenset[int]
    edge: frozenset[int]

    def _reached(self, address: Address) -> bool:
        expected = self.listening[address] | self.edge
        if not expected:
            return address in self.refused
        return bool(expected & self.tcp[address])

    @property
    def failures(self) -> list[str]:
        """Why the scan proves no subset, empty when it does."""
        result = [
            f"no TCP port the infinito container holds on every address of "
            f"{address}'s family answered on {address}, so the scan did not "
            "reach it"
            for address in (self.ipv4, self.ipv6)
            if not self._reached(address)
        ]
        result += [
            f"edge tcp {port} is not open on {address}"
            for port in sorted(self.edge)
            for address in (self.ipv4, self.ipv6)
            if port not in self.tcp[address]
        ]
        result += [
            f"tcp {port} is open on IPv6 but not on IPv4"
            for port in sorted(self.tcp[self.ipv6] - self.tcp[self.ipv4])
        ]
        result += [
            f"tcp {port} of the local band is open on IPv6"
            for port in sorted(self.tcp[self.ipv6] & self.local)
        ]
        for port, states in sorted(self.udp.items()):
            state4, state6 = states[self.ipv4], states[self.ipv6]
            if state6 != ANSWERED and not (state6 == SILENT and port in self.udp6):
                continue
            if state4 not in UDP_OPEN:
                result.append(f"udp {port} is {state6} on IPv6 but {state4} on IPv4")
            if port in self.local:
                result.append(f"udp {port} of the local band is {state6} on IPv6")
        return result


def probe(runner: Runner, container: str, client: str, edge: frozenset[int]) -> Report:
    """Scan both addresses of the infinito container from its outer network.

    Args:
        runner: runs a command, :func:`reachability.run` outside tests.
        container: the infinito container that holds the inner Docker.
        client: the image of the client, a Python.
        edge: what :func:`edge_ports` returned for a Swarm manager, empty
            otherwise.

    Raises:
        RuntimeError: the container has no IPv4 address on the network that
            carries its IPv6 address.
    """
    network, settings = uplink_network(runner, container)
    if not settings["IPAddress"]:
        raise RuntimeError(f"{container} has no IPv4 address on {network}")
    ipv4 = IPv4Address(settings["IPAddress"])
    ipv6 = IPv6Address(settings["GlobalIPv6Address"])
    listening = {
        ipv4: frozenset(
            item.port
            for item in sockets(runner, container, "tcp")
            if item.address == IPv4Address(0)
        ),
        ipv6: frozenset(
            item.port
            for item in sockets(runner, container, "tcp6")
            if item.address == IPv6Address(0)
        ),
    }
    ports = udp_candidates(runner, container)
    return Report(
        ipv4,
        ipv6,
        *scan_tcp(runner, network, (ipv4, ipv6), client),
        listening,
        probe_udp(runner, network, (ipv4, ipv6), client, list(ports)),
        frozenset(port for port, ipv6_served in ports.items() if ipv6_served),
        local_band(),
        edge,
    )
