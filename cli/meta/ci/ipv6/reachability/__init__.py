"""Which family a glibc and a musl client use to reach a dual-stack container.

For every network of the inner Docker with IPv6 enabled, and every running
container on it that serves a TCP port to IPv6 clients, a Debian (glibc) and
an Alpine (musl) client join the network, resolve the container's name and
connect to the first address. glibc must pick the network's IPv6 /64 and musl
its IPv4 subnet, and both connects must succeed.

CLI: ``python -m cli.meta.ci.ipv6.reachability --container <infinito container>``.
"""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from ipaddress import IPv4Network, IPv6Network, ip_address, ip_network
from typing import TYPE_CHECKING

from cli.meta.ci.ipv6.listeners import parse, serves_ipv6

if TYPE_CHECKING:
    from collections.abc import Callable

    Runner = Callable[[list[str]], subprocess.CompletedProcess[str]]

CLIENT_PROBE = (
    "import socket, sys\n"
    "family, kind, _, _, address = socket.getaddrinfo(\n"
    "    sys.argv[1], int(sys.argv[2]), type=socket.SOCK_STREAM\n"
    ")[0]\n"
    "with socket.socket(family, kind) as client:\n"
    "    client.settimeout(5)\n"
    "    client.connect(address)\n"
    "print(address[0])\n"
)


@dataclass(frozen=True)
class Target:
    """A container the clients probe.

    Args:
        network: the dual-stack network the clients join.
        subnet4: the network's IPv4 subnet.
        subnet6: the network's IPv6 subnet.
        container: the container name, which the network's DNS resolves.
        ports: the TCP ports the container serves to IPv6 clients, ascending.
    """

    network: str
    subnet4: IPv4Network
    subnet6: IPv6Network
    container: str
    ports: tuple[int, ...]

    @property
    def port(self) -> int:
        """The lowest TCP port the container serves to IPv6 clients."""
        return self.ports[0]


@dataclass(frozen=True)
class Probe:
    """One client's attempt.

    Args:
        target: what the client probed.
        client: ``glibc`` or ``musl``.
        address: the first address the client resolved and connected to,
            empty when it failed.
        error: the last line the client printed on failure, empty otherwise.
        ok: whether the client connected to an address in the subnet of the
            family its libc prefers.
    """

    target: Target
    client: str
    address: str
    error: str
    ok: bool


def run(argv: list[str]) -> subprocess.CompletedProcess[str]:
    """Run a command and capture its text output.

    Args:
        argv: the command.
    """
    return subprocess.run(argv, capture_output=True, text=True, check=False)


def checked(runner: Runner, argv: list[str]) -> str:
    """Run a command that must succeed and return its standard output.

    Args:
        runner: runs a command, :func:`run` outside tests.
        argv: the command.

    Raises:
        RuntimeError: the command exited non-zero.
    """
    done = runner(argv)
    if done.returncode != 0:
        raise RuntimeError(f"{' '.join(argv[:6])} failed: {done.stderr.strip()}")
    return done.stdout


def _subnet(network: dict, version: int) -> IPv4Network | IPv6Network:
    for entry in (network.get("IPAM") or {}).get("Config") or []:
        subnet = ip_network(entry["Subnet"])
        if subnet.version == version:
            return subnet
    raise RuntimeError(f"network {network['Name']} has no IPv{version} subnet")


def _ports_on_ipv6(runner: Runner, container: str, name: str) -> list[int]:
    pid = checked(
        runner,
        [
            "docker",
            "exec",
            container,
            "docker",
            "inspect",
            "--format",
            "{{.State.Pid}}",
            name,
        ],
    ).strip()
    rows = [
        f"{name} {table} {line}"
        for table in ("tcp", "tcp6")
        for line in checked(
            runner, ["docker", "exec", container, "cat", f"/proc/{pid}/net/{table}"]
        ).splitlines()
    ]
    _, listeners = parse(rows)
    return sorted({item.port for item in listeners if serves_ipv6(item.address)})


def targets(runner: Runner, container: str) -> list[Target]:
    """The containers of the dual-stack networks of the inner Docker.

    Args:
        runner: runs a command, :func:`run` outside tests.
        container: the infinito container that holds the inner Docker.

    Returns:
        One target per container with a TCP port on IPv6, sorted by network
        and container; a container without one is left out.
    """
    docker = ["docker", "exec", container, "docker", "network"]
    ids = checked(runner, [*docker, "ls", "--quiet"]).split()
    if not ids:
        return []
    found = []
    for network in json.loads(checked(runner, [*docker, "inspect", *ids])):
        if not network.get("EnableIPv6"):
            continue
        subnet4, subnet6 = _subnet(network, 4), _subnet(network, 6)
        for member in (network.get("Containers") or {}).values():
            ports = _ports_on_ipv6(runner, container, member["Name"])
            if ports:
                found.append(
                    Target(
                        network["Name"], subnet4, subnet6, member["Name"], tuple(ports)
                    )
                )
    return sorted(found, key=lambda t: (t.network, t.container))


def probe(
    runner: Runner, container: str, target: Target, glibc: str, musl: str
) -> list[Probe]:
    """Let both clients resolve and connect to one target.

    Args:
        runner: runs a command, :func:`run` outside tests.
        container: the infinito container that holds the inner Docker.
        target: what both clients probe.
        glibc: the image of the glibc client, a Debian Python.
        musl: the image of the musl client, an Alpine Python.
    """
    probes = []
    for client, image, version in (("glibc", glibc, 6), ("musl", musl, 4)):
        done = runner(
            [
                "docker",
                "exec",
                container,
                "docker",
                "run",
                "--rm",
                "--network",
                target.network,
                image,
                "python",
                "-c",
                CLIENT_PROBE,
                target.container,
                str(target.port),
            ]
        )
        if done.returncode != 0:
            lines = (done.stderr or done.stdout).strip().splitlines()
            probes.append(Probe(target, client, "", lines[-1] if lines else "", False))
            continue
        address = done.stdout.strip()
        subnet = target.subnet6 if version == 6 else target.subnet4
        probes.append(Probe(target, client, address, "", ip_address(address) in subnet))
    return probes
