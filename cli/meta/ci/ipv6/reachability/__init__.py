"""Which family a glibc and a musl client use to reach a dual-stack container.

For every network of the inner Docker with IPv6 enabled, and every running
container on it that serves a TCP port to IPv6 clients, a Debian (glibc) and
an Alpine (musl) client join the network, resolve the container's name and
connect to the first address. glibc must pick the network's IPv6 /64 and musl
its IPv4 subnet, and both connects must succeed. The Alpine image then
connects over IPv4 to every port the container serves to IPv6 clients, which
catches an IPv6 socket with ``IPV6_V6ONLY`` and no IPv4 twin.

CLI: ``python -m cli.meta.ci.ipv6.reachability --container <infinito container>``.
"""

from __future__ import annotations

import json
import re
import subprocess
from dataclasses import dataclass
from ipaddress import IPv4Network, IPv6Network, ip_address, ip_network
from typing import TYPE_CHECKING

from cli.meta.ci.ipv6.listeners import parse, serves_ipv6
from utils.networks.dual_stack import IPV6_OFF_SYSCTL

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
IPV4_SWEEP = (
    "import socket, sys\n"
    "for port in sys.argv[2:]:\n"
    "    address = socket.getaddrinfo(\n"
    "        sys.argv[1], int(port), socket.AF_INET, socket.SOCK_STREAM\n"
    "    )[0][4]\n"
    "    try:\n"
    "        socket.create_connection(address, timeout=5).close()\n"
    "    except OSError as exc:\n"
    "        print(port, address[0], type(exc).__name__)\n"
    "    else:\n"
    "        print(port, address[0], 'ok')\n"
)
SWEEP_CLIENT = "ipv4"
SWEEP_OK = "ok"
CONTAINER_ID = re.compile(r"[0-9a-f]{64}")
SWARM_GATEWAY = "docker_gwbridge"
STATE_FORMAT = (
    f'{{{{.State.Pid}}}} {{{{index .HostConfig.Sysctls "{IPV6_OFF_SYSCTL}"}}}}'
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
        client: ``glibc``, ``musl``, or ``ipv4`` for the IPv4 connect to one
            port the container serves to IPv6 clients.
        port: the TCP port the client connected to.
        address: the address the client resolved, empty when it reported none.
        error: what the client reported on failure, empty otherwise.
        ok: whether the client connected to an address in the subnet of the
            family it is meant to use.
    """

    target: Target
    client: str
    port: int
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
    pid, *ipv6_off = checked(
        runner,
        [
            "docker",
            "exec",
            container,
            "docker",
            "inspect",
            "--format",
            STATE_FORMAT,
            name,
        ],
    ).split()
    if ipv6_off == ["1"]:
        return []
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
        and container; a container without one is left out, and so is one
        that runs with ``IPV6_OFF_SYSCTL``, whose ``[::]`` socket only ever
        sees IPv4 clients although Docker reports an IPv6 address. A Swarm node
        lists load-balancer and ingress endpoints next to its containers,
        which are left out too, and so is :data:`SWARM_GATEWAY`, whose
        members cannot reach each other.
    """
    docker = ["docker", "exec", container, "docker", "network"]
    ids = checked(runner, [*docker, "ls", "--quiet"]).split()
    if not ids:
        return []
    found = []
    for network in json.loads(checked(runner, [*docker, "inspect", *ids])):
        if not network.get("EnableIPv6") or network["Name"] == SWARM_GATEWAY:
            continue
        subnet4, subnet6 = _subnet(network, 4), _subnet(network, 6)
        for key, member in (network.get("Containers") or {}).items():
            if not CONTAINER_ID.fullmatch(key):
                continue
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
            probes.append(
                Probe(target, client, target.port, "", _last_line(done), False)
            )
            continue
        address = done.stdout.strip()
        subnet = target.subnet6 if version == 6 else target.subnet4
        probes.append(
            Probe(
                target, client, target.port, address, "", ip_address(address) in subnet
            )
        )
    return probes


def _last_line(done: subprocess.CompletedProcess[str]) -> str:
    lines = (done.stderr or done.stdout).strip().splitlines()
    return lines[-1] if lines else ""


def sweep(runner: Runner, container: str, target: Target, musl: str) -> list[Probe]:
    """Connect over IPv4 to every port one target serves to IPv6 clients.

    Args:
        runner: runs a command, :func:`run` outside tests.
        container: the infinito container that holds the inner Docker.
        target: the container whose ports the client connects to.
        musl: the image of the client, an Alpine Python.

    Returns:
        One probe per port of ``target.ports``, in their order.
    """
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
            musl,
            "python",
            "-c",
            IPV4_SWEEP,
            target.container,
            *(str(port) for port in target.ports),
        ]
    )
    answers: dict[int, tuple[str, str]] = {}
    for line in done.stdout.splitlines():
        fields = line.split()
        if len(fields) == 3 and fields[0].isdigit():
            answers[int(fields[0])] = (fields[1], fields[2])
    missing = (_last_line(done) if done.returncode else "") or "no answer"
    probes = []
    for port in target.ports:
        address, outcome = answers.get(port, ("", missing))
        ok = outcome == SWEEP_OK and ip_address(address) in target.subnet4
        error = "" if outcome == SWEEP_OK else outcome
        probes.append(Probe(target, SWEEP_CLIENT, port, address, error, ok))
    return probes
