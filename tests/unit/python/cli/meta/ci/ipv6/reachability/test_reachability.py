# covers: cli/meta/ci/ipv6/reachability/__main__.py
from __future__ import annotations

import hashlib
import io
import json
import subprocess
import sys
import unittest
import unittest.mock as mock
from contextlib import redirect_stderr, redirect_stdout
from ipaddress import IPv4Address, ip_address, ip_network

from cli.meta.ci.ipv6 import reachability
from cli.meta.ci.ipv6.reachability import Target, probe, sweep, targets
from cli.meta.ci.ipv6.reachability.__main__ import main

INFINITO = "infinito"
GLIBC_CLIENT = "python:glibc"
MUSL_CLIENT = "python:musl"
CLIENTS = ["--glibc-client", GLIBC_CLIENT, "--musl-client", MUSL_CLIENT]
ANY4 = str(IPv4Address(0))
SUBNET4 = "10.192.31.0/24"
SUBNET6 = "fd3f:6fa1:8374:1f::/64"
ULA = "fd3f:6fa1:8374:1f::2"
IPV4 = "10.192.31.2"
TARGET = Target(
    "matomo", ip_network(SUBNET4), ip_network(SUBNET6), "matomo", (80, 8080)
)
SWEEP_OK = (0, f"80 {IPV4} ok\n8080 {IPV4} ok\n")


def _hex(address: str) -> str:
    packed = ip_address(address).packed
    return "".join(
        f"{int.from_bytes(packed[i : i + 4], sys.byteorder):08X}"
        for i in range(0, len(packed), 4)
    )


def _table(*sockets: tuple[str, int]) -> str:
    lines = ["  sl  local_address rem_address   st"]
    for number, (address, port) in enumerate(sockets):
        remote = _hex("::" if ":" in address else ANY4)
        lines.append(f"   {number}: {_hex(address)}:{port:04X} {remote}:0000 0A 0")
    return "\n".join(lines) + "\n"


def _id(name: str) -> str:
    return hashlib.sha256(name.encode()).hexdigest()


def _network(name: str, ipv6: bool, members: list[str]) -> dict:
    config = [{"Subnet": SUBNET4}] + ([{"Subnet": SUBNET6}] if ipv6 else [])
    return {
        "Name": name,
        "EnableIPv6": ipv6,
        "IPAM": {"Config": config},
        "Containers": {_id(m): {"Name": m} for m in members},
    }


class FakeDocker:
    def __init__(
        self,
        networks: list[dict],
        clients: dict[str, tuple[int, str]],
        sweep: tuple[int, str],
    ):
        self.networks = networks
        self.clients = clients
        self.sweep = sweep
        self.sweeps: list[list[str]] = []
        self.tables = {
            "/proc/101/net/tcp": _table((ANY4, 80)),
            "/proc/101/net/tcp6": _table(("::", 8080), ("::", 80)),
            "/proc/102/net/tcp": _table(("127.0.0.1", 9000)),
            "/proc/102/net/tcp6": _table(),
        }
        self.pids = {"matomo": "101", "worker": "102"}
        self.ipv6_off: set[str] = set()

    def __call__(self, argv: list[str]) -> subprocess.CompletedProcess[str]:
        assert argv[:3] == ["docker", "exec", INFINITO], argv
        rest = argv[3:]
        out, code = "", 0
        if rest == ["docker", "network", "ls", "--quiet"]:
            out = " ".join(n["Name"] for n in self.networks)
        elif rest[:3] == ["docker", "network", "inspect"]:
            out = json.dumps(self.networks)
        elif rest[:4] == ["docker", "inspect", "--format", reachability.STATE_FORMAT]:
            off = "1" if rest[-1] in self.ipv6_off else ""
            out = f"{self.pids[rest[-1]]} {off}\n"
        elif rest[0] == "cat":
            out = self.tables[rest[1]]
        elif rest[:2] == ["docker", "run"] and rest[8] == reachability.IPV4_SWEEP:
            self.sweeps.append([rest[5], *rest[9:]])
            code, out = self.sweep
        elif rest[:2] == ["docker", "run"]:
            code, out = self.clients[rest[5]]
        else:
            raise AssertionError(argv)
        if code:
            return subprocess.CompletedProcess(argv, code, "", out)
        return subprocess.CompletedProcess(argv, 0, out, "")


def _docker(
    clients: dict[str, tuple[int, str]] | None = None,
    sweep: tuple[int, str] | None = None,
) -> FakeDocker:
    return FakeDocker(
        [
            _network("matomo", True, ["matomo", "worker"]),
            _network("mariadb", False, ["mariadb"]),
        ],
        clients or {GLIBC_CLIENT: (0, ULA + "\n"), MUSL_CLIENT: (0, IPV4 + "\n")},
        sweep or SWEEP_OK,
    )


class TestTargets(unittest.TestCase):
    def test_a_dual_stack_container_is_probed_on_its_lowest_ipv6_port(self):
        self.assertEqual([TARGET], targets(_docker(), INFINITO))

    def test_a_container_with_ipv6_off_is_left_out_despite_its_ipv6_socket(self):
        docker = _docker()
        docker.ipv6_off.add("matomo")
        self.assertEqual([], targets(docker, INFINITO))

    def test_no_network_means_no_target(self):
        self.assertEqual([], targets(FakeDocker([], {}, SWEEP_OK), INFINITO))

    def test_swarm_endpoints_that_are_no_container_are_left_out(self):
        network = _network("matomo", True, ["matomo"])
        network["Containers"]["lb-matomo"] = {"Name": "matomo-endpoint"}
        network["Containers"]["ingress-sbox"] = {"Name": "ingress-endpoint"}
        self.assertEqual(
            [TARGET], targets(FakeDocker([network], {}, SWEEP_OK), INFINITO)
        )

    def test_the_swarm_gateway_bridge_is_left_out(self):
        gateway = _network(reachability.SWARM_GATEWAY, True, ["matomo"])
        self.assertEqual([], targets(FakeDocker([gateway], {}, SWEEP_OK), INFINITO))

    def test_a_dual_stack_network_without_ipv4_is_refused(self):
        network = _network("matomo", True, ["matomo"])
        network["IPAM"]["Config"] = [{"Subnet": SUBNET6}]
        with self.assertRaisesRegex(RuntimeError, "no IPv4 subnet"):
            targets(FakeDocker([network], {}, SWEEP_OK), INFINITO)

    def test_a_failing_docker_command_is_refused(self):
        def broken(argv):
            return subprocess.CompletedProcess(argv, 1, "", "daemon gone")

        with self.assertRaisesRegex(RuntimeError, "daemon gone"):
            targets(broken, INFINITO)


def _probe(docker: FakeDocker) -> list[reachability.Probe]:
    return probe(docker, INFINITO, TARGET, GLIBC_CLIENT, MUSL_CLIENT)


class TestProbe(unittest.TestCase):
    def test_glibc_reaches_the_ula_and_musl_the_ipv4_address(self):
        results = _probe(_docker())
        self.assertEqual(
            [("glibc", ULA, True), ("musl", IPV4, True)],
            [(r.client, r.address, r.ok) for r in results],
        )

    def test_glibc_on_ipv4_fails(self):
        docker = _docker({GLIBC_CLIENT: (0, IPV4), MUSL_CLIENT: (0, IPV4)})
        self.assertEqual([False, True], [r.ok for r in _probe(docker)])

    def test_musl_on_the_ula_fails(self):
        docker = _docker({GLIBC_CLIENT: (0, ULA), MUSL_CLIENT: (0, ULA)})
        self.assertEqual([True, False], [r.ok for r in _probe(docker)])

    def test_a_refused_connect_fails_with_the_clients_last_line(self):
        docker = _docker(
            {
                GLIBC_CLIENT: (1, "Traceback\nConnectionRefusedError: [Errno 111]"),
                MUSL_CLIENT: (0, IPV4),
            }
        )
        glibc = _probe(docker)[0]
        self.assertFalse(glibc.ok)
        self.assertEqual("", glibc.address)
        self.assertEqual("ConnectionRefusedError: [Errno 111]", glibc.error)

    def test_both_clients_connect_to_the_lowest_port(self):
        self.assertEqual([80, 80], [r.port for r in _probe(_docker())])


def _sweep(docker: FakeDocker) -> list[reachability.Probe]:
    return sweep(docker, INFINITO, TARGET, MUSL_CLIENT)


class TestSweep(unittest.TestCase):
    def test_the_musl_image_connects_to_every_ipv6_port_over_ipv4(self):
        docker = _docker()
        results = _sweep(docker)
        self.assertEqual([[MUSL_CLIENT, "matomo", "80", "8080"]], docker.sweeps)
        self.assertEqual(
            [("ipv4", 80, IPV4, "", True), ("ipv4", 8080, IPV4, "", True)],
            [(r.client, r.port, r.address, r.error, r.ok) for r in results],
        )

    def test_a_port_refusing_ipv4_fails_with_the_error(self):
        docker = _docker(
            sweep=(0, f"80 {IPV4} ok\n8080 {IPV4} ConnectionRefusedError\n")
        )
        refused = _sweep(docker)[1]
        self.assertFalse(refused.ok)
        self.assertEqual(IPV4, refused.address)
        self.assertEqual("ConnectionRefusedError", refused.error)

    def test_an_address_outside_the_ipv4_subnet_fails(self):
        docker = _docker(sweep=(0, "80 10.0.0.9 ok\n8080 10.0.0.9 ok\n"))
        self.assertEqual([False, False], [r.ok for r in _sweep(docker)])

    def test_a_crashed_client_fails_every_port_with_its_last_line(self):
        docker = _docker(sweep=(1, "Traceback\nsocket.gaierror: [Errno -2] Name"))
        results = _sweep(docker)
        self.assertEqual([False, False], [r.ok for r in results])
        self.assertEqual(
            {"socket.gaierror: [Errno -2] Name"}, {r.error for r in results}
        )

    def test_a_port_the_client_never_reported_fails(self):
        docker = _docker(sweep=(0, f"80 {IPV4} ok\n"))
        self.assertEqual("no answer", _sweep(docker)[1].error)


class TestMain(unittest.TestCase):
    def _main(self, docker: FakeDocker) -> tuple[int, str]:
        out = io.StringIO()
        with (
            mock.patch.object(reachability.__main__, "run", docker),
            redirect_stdout(out),
        ):
            code = main(["--container", INFINITO, *CLIENTS])
        return code, out.getvalue()

    def test_both_client_images_are_required(self):
        for missing in ("--glibc-client", "--musl-client"):
            argv = ["--container", INFINITO, *CLIENTS]
            del argv[argv.index(missing) : argv.index(missing) + 2]
            with (
                self.subTest(missing=missing),
                redirect_stderr(io.StringIO()),
                self.assertRaises(SystemExit),
            ):
                main(argv)

    def test_both_clients_reaching_their_family_pass(self):
        code, out = self._main(_docker())
        self.assertEqual(0, code)
        self.assertIn(f"[reachability] matomo: glibc -> matomo:80 via {ULA} ok", out)
        self.assertIn(f"[reachability] matomo: musl -> matomo:80 via {IPV4} ok", out)
        self.assertIn(f"[reachability] matomo: ipv4 -> matomo:8080 via {IPV4} ok", out)
        self.assertIn("1 dual-stack containers, 4 probes, 0 failed", out)

    def test_a_failed_probe_fails(self):
        code, out = self._main(
            _docker({GLIBC_CLIENT: (1, "boom"), MUSL_CLIENT: (0, IPV4)})
        )
        self.assertEqual(1, code)
        self.assertIn("glibc -> matomo:80 via - FAILED boom", out)

    def test_a_port_refusing_ipv4_fails(self):
        code, out = self._main(
            _docker(sweep=(0, f"80 {IPV4} ok\n8080 {IPV4} ConnectionRefusedError\n"))
        )
        self.assertEqual(1, code)
        self.assertIn(
            f"ipv4 -> matomo:8080 via {IPV4} FAILED ConnectionRefusedError", out
        )
        self.assertIn("4 probes, 1 failed", out)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
