# covers: cli/meta/ci/ipv6/isolation/__main__.py
from __future__ import annotations

import io
import json
import subprocess
import sys
import unittest
import unittest.mock as mock
from contextlib import redirect_stderr, redirect_stdout
from ipaddress import ip_address, ip_network

from cli.meta.ci.ipv6 import isolation, reachability
from cli.meta.ci.ipv6.isolation import (
    CLOSED_PORT,
    CONNECT,
    Target,
    control_port,
    probe,
    targets,
    uplink,
)
from cli.meta.ci.ipv6.isolation.__main__ import main

INFINITO = "infinito"
MUSL_CLIENT = "python:musl"
OUTER = "infinito_default"
VIA = "fd00:a::10"
SUBNET6 = "fd3f:6fa1:8374:1f::/64"
GATEWAY = "fd3f:6fa1:8374:1f::1"
ULA = "fd3f:6fa1:8374:1f::2"
FOUND = reachability.Target(
    "matomo", ip_network("10.192.31.0/24"), ip_network(SUBNET6), "matomo", (80, 8080)
)
TARGET = Target(
    "matomo", ip_network(SUBNET6), ip_address(GATEWAY), "matomo", ip_address(ULA), 80
)
LOOPBACK_ONLY = {"80/tcp": [{"HostIp": "127.0.0.1", "HostPort": "8080"}]}


def _hex(address: str) -> str:
    packed = ip_address(address).packed
    return "".join(
        f"{int.from_bytes(packed[i : i + 4], sys.byteorder):08X}"
        for i in range(0, len(packed), 4)
    )


def _table(*sockets: tuple[str, int]) -> str:
    lines = ["  sl  local_address rem_address   st"]
    for number, (address, port) in enumerate(sockets):
        lines.append(f"   {number}: {_hex(address)}:{port:04X} {_hex('::')}:0000 0A 0")
    return "\n".join(lines) + "\n"


class FakeDocker:
    def __init__(self) -> None:
        self.ports = LOOPBACK_ONLY
        self.local = "ok"
        self.remote = "ok TimeoutError"
        self.outer = {OUTER: {"GlobalIPv6Address": VIA}}
        self.host = _table(("::1", 22), ("::", 443), ("::", 80))
        self.calls: list[list[str]] = []

    def __call__(self, argv: list[str]) -> subprocess.CompletedProcess[str]:
        self.calls.append(argv)
        if argv[:3] == ["docker", "exec", INFINITO]:
            rest = argv[3:]
            if rest == ["cat", "/proc/net/tcp6"]:
                out = self.host
            elif rest[:2] == ["docker", "inspect"]:
                out = json.dumps(
                    [
                        {
                            "Name": "/matomo",
                            "NetworkSettings": {
                                "Ports": self.ports,
                                "Networks": {
                                    "matomo": {
                                        "GlobalIPv6Address": ULA,
                                        "IPv6Gateway": GATEWAY,
                                    }
                                },
                            },
                        }
                    ]
                )
            elif rest[:2] == ["docker", "run"]:
                out = self.local
            else:
                raise AssertionError(argv)
        elif argv[:2] == ["docker", "inspect"]:
            out = json.dumps([{"NetworkSettings": {"Networks": self.outer}}])
        elif argv[:2] == ["docker", "run"]:
            out = self.remote
        else:
            raise AssertionError(argv)
        return subprocess.CompletedProcess(argv, 0, out + "\n", "")

    def run(self, prefix: list[str]) -> list[str]:
        return next(call for call in self.calls if call[: len(prefix)] == prefix)


def _docker(**overrides: object) -> FakeDocker:
    docker = FakeDocker()
    vars(docker).update(overrides)
    return docker


def _found(*items: reachability.Target) -> mock._patch:
    return mock.patch.object(reachability, "targets", return_value=list(items))


class TestTargets(unittest.TestCase):
    def test_a_port_published_on_ipv4_loopback_only_is_a_target(self):
        with _found(FOUND):
            self.assertEqual([TARGET], targets(FakeDocker(), INFINITO))

    def test_a_port_published_on_ipv6_is_left_out(self):
        for host in ("::", ""):
            with self.subTest(host=host), _found(FOUND):
                docker = _docker(ports={"80/tcp": [{"HostIp": host, "HostPort": "80"}]})
                self.assertEqual(8080, targets(docker, INFINITO)[0].port)

    def test_a_udp_publish_does_not_cover_the_tcp_port(self):
        with _found(FOUND):
            docker = _docker(ports={"80/udp": [{"HostIp": "::", "HostPort": "80"}]})
            self.assertEqual(80, targets(docker, INFINITO)[0].port)

    def test_a_container_with_every_port_published_on_ipv6_is_left_out(self):
        published = [{"HostIp": "::", "HostPort": "1"}]
        with _found(FOUND):
            docker = _docker(ports={"80/tcp": published, "8080/tcp": published})
            self.assertEqual([], targets(docker, INFINITO))

    def test_no_dual_stack_container_inspects_nothing(self):
        docker = FakeDocker()
        with _found():
            self.assertEqual([], targets(docker, INFINITO))
        self.assertEqual([], docker.calls)


class TestControls(unittest.TestCase):
    def test_the_uplink_is_the_outer_network_with_an_ipv6_address(self):
        docker = _docker(
            outer={
                "bridge": {"GlobalIPv6Address": ""},
                OUTER: {"GlobalIPv6Address": VIA},
            }
        )
        self.assertEqual((OUTER, ip_address(VIA)), uplink(docker, INFINITO))

    def test_an_uplink_without_ipv6_is_refused(self):
        docker = _docker(outer={OUTER: {"GlobalIPv6Address": ""}})
        with self.assertRaisesRegex(RuntimeError, "no IPv6 address"):
            uplink(docker, INFINITO)

    def test_the_control_port_is_the_lowest_wildcard_ipv6_listener(self):
        self.assertEqual(80, control_port(FakeDocker(), INFINITO))

    def test_a_host_without_a_wildcard_ipv6_listener_gets_a_closed_port(self):
        docker = _docker(host=_table(("::1", 22)))
        self.assertEqual(CLOSED_PORT, control_port(docker, INFINITO))


def _probe(docker: FakeDocker, found: list[Target]) -> list[isolation.Attempt]:
    return probe(docker, INFINITO, found, MUSL_CLIENT)


class TestProbe(unittest.TestCase):
    def test_the_attacker_routes_the_subnet_via_the_infinito_container(self):
        docker = FakeDocker()
        _probe(docker, [TARGET])
        self.assertEqual(
            [
                "docker",
                "run",
                "--rm",
                "--network",
                OUTER,
                "--cap-add",
                "NET_ADMIN",
                MUSL_CLIENT,
                "sh",
                "-c",
                f'ip -6 route add {SUBNET6} via {VIA} && exec python -c "$0" "$@"',
                CONNECT,
                GATEWAY,
                "80",
                ULA,
                "80",
            ],
            docker.run(["docker", "run"]),
        )

    def test_the_local_control_runs_in_the_infinito_network_namespace(self):
        docker = FakeDocker()
        _probe(docker, [TARGET])
        local = docker.run(["docker", "exec", INFINITO, "docker", "run"])
        self.assertEqual(["--network", "host", MUSL_CLIENT], local[6:9])
        self.assertEqual([ULA, "80"], local[-2:])

    def test_a_dropped_attack_with_both_controls_passing_is_isolated(self):
        attempt = _probe(FakeDocker(), [TARGET])[0]
        self.assertEqual(
            ("ok", "ok", "TimeoutError"),
            (attempt.local, attempt.gateway, attempt.attack),
        )
        self.assertEqual("", attempt.failure)

    def test_a_reached_port_fails(self):
        attempt = _probe(_docker(remote="ok ok"), [TARGET])[0]
        self.assertEqual("reached over the injected route", attempt.failure)

    def test_a_closed_port_proves_nothing(self):
        docker = _docker(local="ConnectionRefusedError")
        self.assertIn("does not reach it", _probe(docker, [TARGET])[0].failure)

    def test_a_broken_route_proves_nothing(self):
        docker = _docker(remote="TimeoutError TimeoutError")
        failure = _probe(docker, [TARGET])[0].failure
        self.assertIn("does not reach the gateway", failure)

    def test_a_refusing_gateway_proves_the_route(self):
        docker = _docker(remote="ConnectionRefusedError TimeoutError")
        self.assertEqual("", _probe(docker, [TARGET])[0].failure)

    def test_a_reached_port_behind_a_refusing_gateway_fails(self):
        docker = _docker(remote="ConnectionRefusedError ok")
        self.assertEqual(
            "reached over the injected route", _probe(docker, [TARGET])[0].failure
        )

    def test_a_missing_outcome_is_refused(self):
        with self.assertRaisesRegex(RuntimeError, "2 connects printed 1 outcomes"):
            _probe(_docker(remote="ok"), [TARGET])

    def test_no_target_starts_no_container(self):
        docker = FakeDocker()
        self.assertEqual([], _probe(docker, []))
        self.assertEqual([], docker.calls)


class TestMain(unittest.TestCase):
    def _main(self, docker: FakeDocker, *found: reachability.Target) -> tuple[int, str]:
        out = io.StringIO()
        with (
            mock.patch.object(isolation.__main__, "run", docker),
            _found(*found),
            redirect_stdout(out),
        ):
            code = main(["--container", INFINITO, "--client", MUSL_CLIENT])
        return code, out.getvalue()

    def test_the_client_image_is_required(self):
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            main(["--container", INFINITO])

    def test_an_isolated_port_passes(self):
        code, out = self._main(FakeDocker(), FOUND)
        self.assertEqual(0, code)
        self.assertIn(
            f"[isolation] matomo: matomo [{ULA}]:80 attack TimeoutError, local ok, "
            f"gateway [{GATEWAY}]:80 ok: isolated",
            out,
        )
        self.assertIn("1 ports without an IPv6 publish, 0 failed", out)

    def test_a_reached_port_fails(self):
        code, out = self._main(_docker(remote="ok ok"), FOUND)
        self.assertEqual(1, code)
        self.assertIn("FAILED reached over the injected route", out)

    def test_no_dual_stack_container_passes_with_zero_ports(self):
        code, out = self._main(FakeDocker())
        self.assertEqual(0, code)
        self.assertIn("0 ports without an IPv6 publish, 0 failed", out)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
