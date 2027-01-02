# covers: group_vars/all/08_networks.yml roles/svc-prx-openresty/meta/services.yml
from __future__ import annotations

import io
import json
import subprocess
import sys
import unittest
import unittest.mock as mock
from contextlib import redirect_stderr, redirect_stdout
from ipaddress import IPv4Address, IPv6Address, ip_address

from cli.meta.ci.ipv6 import portscan
from cli.meta.ci.ipv6.portscan import (
    TCP_SCAN,
    UDP_PROBE,
    UDP_ROUNDS,
    Report,
    local_band,
    probe,
    probe_udp,
    scan_tcp,
    udp_candidates,
)
from cli.meta.ci.ipv6.portscan.__main__ import main

INFINITO = "infinito"
CLIENT = "python:musl"
OUTER = "infinito_default"
V4 = "172.30.0.2"
V6 = "fd00:a::10"
IP4 = ip_address(V4)
IP6 = ip_address(V6)
TCP_LISTEN = "0A"
UDP_UNCONNECTED = "07"
ANY4 = str(IPv4Address(0))
ANY6 = str(IPv6Address(0))
BOTH = [{"HostIp": ANY4, "HostPort": "{port}"}, {"HostIp": ANY6, "HostPort": "{port}"}]
IPV4_ONLY = [{"HostIp": ANY4, "HostPort": "{port}"}]


def _hex(address: str) -> str:
    packed = ip_address(address).packed
    return "".join(
        f"{int.from_bytes(packed[i : i + 4], sys.byteorder):08X}"
        for i in range(0, len(packed), 4)
    )


def _table(state: str, *sockets: tuple[str, int]) -> str:
    lines = ["  sl  local_address rem_address   st"]
    for number, (address, port) in enumerate(sockets):
        remote = ANY6 if ":" in address else ANY4
        lines.append(
            f"   {number}: {_hex(address)}:{port:04X} {_hex(remote)}:0000 {state} 0"
        )
    return "\n".join(lines) + "\n"


def _published(bindings: list[dict], *ports: int) -> dict:
    return {
        f"{port}/udp": [
            {key: value.format(port=port) for key, value in binding.items()}
            for binding in bindings
        ]
        for port in ports
    }


class FakeDocker:
    def __init__(self) -> None:
        self.outer = {OUTER: {"GlobalIPv6Address": V6, "IPAddress": V4}}
        self.tables = {
            "tcp": _table(TCP_LISTEN, (ANY4, 22), (ANY4, 3306)),
            "tcp6": _table(TCP_LISTEN, (ANY6, 22), ("::1", 631)),
            "udp": _table(UDP_UNCONNECTED, ("127.0.0.11", 53), (ANY4, 3478)),
            "udp6": _table(UDP_UNCONNECTED, (ANY6, 3478), ("fe80::1", 546)),
        }
        self.dockerd = True
        self.names = "jitsi"
        self.ports = {"jitsi": _published(BOTH, 10000)}
        self.tcp = f"{V4} 22\n{V4} 3306\n{V6} 22"
        self.udp = {
            (3478, V4): "silent",
            (3478, V6): "silent",
            (10000, V4): "silent",
            (10000, V6): "silent",
        }
        self.calls: list[list[str]] = []

    def _udp(self, argv: list[str]) -> str:
        rounds, hosts, ports = int(argv[0]), argv[1:3], argv[3:]
        return "\n".join(
            f"{port} {host} {self.udp[(int(port), host)]}"
            for _ in range(rounds)
            for port in ports
            for host in hosts
        )

    def __call__(self, argv: list[str]) -> subprocess.CompletedProcess[str]:
        self.calls.append(argv)
        if argv[:3] == ["docker", "exec", INFINITO]:
            rest = argv[3:]
            if rest[0] == "cat":
                out = self.tables[rest[1].removeprefix("/proc/net/")]
            elif rest == ["sh", "-c", "command -v dockerd"]:
                return subprocess.CompletedProcess(argv, 0 if self.dockerd else 127)
            elif not self.dockerd:
                raise AssertionError(argv)
            elif rest[:2] == ["docker", "ps"]:
                out = self.names
            elif rest[:2] == ["docker", "inspect"]:
                out = json.dumps(
                    [
                        {
                            "Name": f"/{name}",
                            "NetworkSettings": {"Ports": self.ports[name]},
                        }
                        for name in rest[2:]
                    ]
                )
            else:
                raise AssertionError(argv)
        elif argv[:2] == ["docker", "inspect"]:
            out = json.dumps([{"NetworkSettings": {"Networks": self.outer}}])
        elif argv[:2] == ["docker", "run"]:
            script = argv[8]
            if script == TCP_SCAN:
                out = self.tcp
            elif script == UDP_PROBE:
                out = self._udp(argv[9:])
            else:
                raise AssertionError(argv)
        else:
            raise AssertionError(argv)
        return subprocess.CompletedProcess(argv, 0, out + "\n", "")

    def runs(self) -> list[list[str]]:
        return [call for call in self.calls if call[:2] == ["docker", "run"]]


def _docker(**overrides: object) -> FakeDocker:
    docker = FakeDocker()
    vars(docker).update(overrides)
    return docker


def _report(**overrides: object) -> Report:
    fields = {
        "ipv4": IP4,
        "ipv6": IP6,
        "tcp": {IP4: frozenset({22, 25, 80, 443, 3306}), IP6: frozenset({22, 80, 443})},
        "refused": frozenset({IP4, IP6}),
        "listening": {IP4: frozenset({22}), IP6: frozenset({22})},
        "udp": {},
        "udp6": frozenset(),
        "local": frozenset({53, 3306}),
        "edge": frozenset(),
    }
    fields.update(overrides)
    return Report(**fields)


class TestLocalBand(unittest.TestCase):
    def test_a_port_only_the_local_scope_holds_is_in_the_band(self):
        band = local_band()
        for port in (389, 3306, 5432, 8001, 16492):
            with self.subTest(port=port):
                self.assertIn(port, band)

    def test_a_port_a_public_band_also_holds_is_left_out(self):
        band = local_band()
        for port in (53, 80, 443, 8448, 8499):
            with self.subTest(port=port):
                self.assertNotIn(port, band)


class TestUdpCandidates(unittest.TestCase):
    def test_a_held_port_and_a_publish_are_probed_without_loopback_or_link_local(self):
        self.assertEqual([3478, 10000], list(udp_candidates(FakeDocker(), INFINITO)))

    def test_a_published_range_is_probed_at_both_ends(self):
        ports = {"bbb": _published(BOTH, *range(40000, 40010))}
        docker = _docker(names="bbb", ports=ports)
        self.assertEqual([3478, 40000, 40009], list(udp_candidates(docker, INFINITO)))

    def test_only_an_ipv6_socket_or_publish_serves_a_port_on_ipv6(self):
        docker = _docker(
            names="any both four six",
            ports={
                "any": _published([{"HostIp": "", "HostPort": "{port}"}], 5000),
                "both": _published(BOTH, 5001),
                "four": _published(IPV4_ONLY, 5002, 5004),
                "six": _published([{"HostIp": V6, "HostPort": "{port}"}], 5003, 5004),
            },
        )
        docker.tables["udp"] = _table(UDP_UNCONNECTED, (V4, 53), (ANY4, 3478))
        docker.tables["udp6"] = _table(UDP_UNCONNECTED, ("::1", 53), (ANY6, 3478))
        self.assertEqual(
            {
                53: False,
                3478: True,
                5000: True,
                5001: True,
                5002: False,
                5003: True,
                5004: True,
            },
            udp_candidates(docker, INFINITO),
        )

    def test_a_change_of_host_addresses_or_a_gap_starts_a_new_range(self):
        ports = {
            "bbb": {
                **_published(BOTH, *range(40000, 40005)),
                **_published(IPV4_ONLY, *range(40005, 40010)),
                **_published(BOTH, 40012),
            }
        }
        docker = _docker(names="bbb", ports=ports)
        self.assertEqual(
            [3478, 40000, 40004, 40005, 40009, 40012],
            list(udp_candidates(docker, INFINITO)),
        )

    def test_a_tcp_publish_is_left_out(self):
        ports = {"web": {"443/tcp": [{"HostIp": "::", "HostPort": "443"}]}}
        self.assertEqual(
            [3478], list(udp_candidates(_docker(names="web", ports=ports), INFINITO))
        )

    def test_a_host_without_dockerd_is_probed_at_its_own_sockets_only(self):
        self.assertEqual({3478: True}, udp_candidates(_docker(dockerd=False), INFINITO))

    def test_no_running_container_inspects_nothing(self):
        docker = _docker(names="")
        self.assertEqual([3478], list(udp_candidates(docker, INFINITO)))
        self.assertFalse(
            [call for call in docker.calls if call[3:5] == ["docker", "inspect"]]
        )


class TestScanTcp(unittest.TestCase):
    def test_the_client_scans_both_addresses_from_the_outer_network(self):
        docker = FakeDocker()
        found = scan_tcp(docker, OUTER, (IP4, IP6), CLIENT)
        self.assertEqual(
            [
                "docker",
                "run",
                "--rm",
                "--network",
                OUTER,
                CLIENT,
                "python",
                "-c",
                TCP_SCAN,
                V4,
                V6,
            ],
            docker.runs()[0],
        )
        self.assertEqual(
            ({IP4: frozenset({22, 3306}), IP6: frozenset({22})}, frozenset()), found
        )

    def test_an_address_without_an_open_port_maps_to_an_empty_set(self):
        found = scan_tcp(_docker(tcp=""), OUTER, (IP4, IP6), CLIENT)
        self.assertEqual(({IP4: frozenset(), IP6: frozenset()}, frozenset()), found)

    def test_an_address_that_refused_a_connect_is_named(self):
        docker = _docker(tcp=f"{V4} 22\n{V6} refused")
        self.assertEqual(
            ({IP4: frozenset({22}), IP6: frozenset()}, frozenset({IP6})),
            scan_tcp(docker, OUTER, (IP4, IP6), CLIENT),
        )


class TestProbeUdp(unittest.TestCase):
    def _states(self, *rounds: str) -> str:
        lines = [f"3478 {V4} silent" for _ in range(UDP_ROUNDS)]
        lines += [f"3478 {V6} {state}" for state in rounds]
        docker = _docker()
        docker._udp = lambda argv: "\n".join(lines)
        return probe_udp(docker, OUTER, (IP4, IP6), CLIENT, [3478])[3478][IP6]

    def test_the_client_gets_the_rounds_both_addresses_and_the_ports(self):
        docker = FakeDocker()
        probe_udp(docker, OUTER, (IP4, IP6), CLIENT, [3478, 10000])
        self.assertEqual(
            [
                "docker",
                "run",
                "--rm",
                "--network",
                OUTER,
                CLIENT,
                "python",
                "-c",
                UDP_PROBE,
                str(UDP_ROUNDS),
                V4,
                V6,
                "3478",
                "10000",
            ],
            docker.runs()[0],
        )

    def test_a_reply_beats_a_refusal_and_a_refusal_beats_silence(self):
        self.assertEqual("answered", self._states("refused", "answered"))
        self.assertEqual("refused", self._states("silent", "refused"))
        self.assertEqual("silent", self._states("silent", "silent"))

    def test_an_exception_counts_only_without_another_state(self):
        self.assertEqual("silent", self._states("OSError", "silent"))
        self.assertEqual("OSError", self._states("OSError", "OSError"))

    def test_a_missing_round_fails(self):
        with self.assertRaisesRegex(RuntimeError, f"printed 1 of {UDP_ROUNDS} states"):
            self._states("silent")

    def test_no_candidate_starts_no_container(self):
        docker = FakeDocker()
        self.assertEqual({}, probe_udp(docker, OUTER, (IP4, IP6), CLIENT, []))
        self.assertEqual([], docker.runs())


class TestFailures(unittest.TestCase):
    def test_ipv6_ports_that_are_a_subset_outside_the_local_band_pass(self):
        self.assertEqual([], _report().failures)

    def test_a_tcp_port_open_only_on_ipv6_fails(self):
        tcp = {IP4: frozenset({22, 80}), IP6: frozenset({22, 80, 9100})}
        self.assertEqual(
            ["tcp 9100 is open on IPv6 but not on IPv4"], _report(tcp=tcp).failures
        )

    def test_a_local_band_tcp_port_open_on_ipv6_fails(self):
        tcp = {IP4: frozenset({22, 3306}), IP6: frozenset({22, 3306})}
        self.assertEqual(
            ["tcp 3306 of the local band is open on IPv6"], _report(tcp=tcp).failures
        )

    def test_an_address_where_no_wildcard_listener_answered_fails(self):
        tcp = {IP4: frozenset({22}), IP6: frozenset()}
        failures = _report(tcp=tcp).failures
        self.assertEqual(1, len(failures))
        self.assertIn(f"answered on {V6}, so the scan did not reach it", failures[0])

    def test_a_refused_connect_proves_the_reach_where_no_socket_listens(self):
        tcp = {IP4: frozenset({22}), IP6: frozenset()}
        listening = {IP4: frozenset({22}), IP6: frozenset()}
        self.assertEqual([], _report(tcp=tcp, listening=listening).failures)
        failures = _report(
            tcp=tcp, listening=listening, refused=frozenset({IP4})
        ).failures
        self.assertEqual(1, len(failures))
        self.assertIn(f"answered on {V6}, so the scan did not reach it", failures[0])

    def test_a_udp_port_served_on_ipv6_and_silent_there_but_refused_on_ipv4_fails(self):
        udp = {3478: {IP4: "refused", IP6: "silent"}}
        self.assertEqual(
            ["udp 3478 is silent on IPv6 but refused on IPv4"],
            _report(udp=udp, udp6=frozenset({3478})).failures,
        )

    def test_a_udp_port_served_only_on_ipv4_and_silent_on_ipv6_passes(self):
        udp = {53: {IP4: "refused", IP6: "silent"}}
        self.assertEqual([], _report(udp=udp).failures)

    def test_a_udp_port_that_answers_on_ipv6_fails_without_a_known_server(self):
        udp = {3478: {IP4: "refused", IP6: "answered"}}
        self.assertEqual(
            ["udp 3478 is answered on IPv6 but refused on IPv4"],
            _report(udp=udp).failures,
        )

    def test_a_udp_port_refused_on_ipv6_or_open_on_both_passes(self):
        udp = {
            3478: {IP4: "silent", IP6: "silent"},
            10000: {IP4: "answered", IP6: "refused"},
            10001: {IP4: "refused", IP6: "refused"},
        }
        self.assertEqual([], _report(udp=udp).failures)

    def test_a_local_band_udp_port_not_refused_on_ipv6_fails(self):
        udp = {53: {IP4: "silent", IP6: "answered"}}
        self.assertEqual(
            ["udp 53 of the local band is answered on IPv6"], _report(udp=udp).failures
        )

    def test_a_local_band_udp_port_served_on_ipv6_fails_when_silent(self):
        udp = {53: {IP4: "silent", IP6: "silent"}}
        self.assertEqual(
            ["udp 53 of the local band is silent on IPv6"],
            _report(udp=udp, udp6=frozenset({53})).failures,
        )


EDGE = frozenset({80, 443})


def _no_socket() -> dict:
    return {IP4: frozenset(), IP6: frozenset()}


class TestEdgeFailures(unittest.TestCase):
    def test_an_edge_open_on_both_addresses_proves_the_reach_without_a_socket(self):
        tcp = {IP4: frozenset({80, 443, 2377}), IP6: frozenset({80, 443})}
        report = _report(tcp=tcp, listening=_no_socket(), edge=EDGE)
        self.assertEqual([], report.failures)

    def test_an_edge_port_closed_on_ipv6_fails(self):
        tcp = {IP4: frozenset({80, 443}), IP6: frozenset({80})}
        report = _report(tcp=tcp, listening=_no_socket(), edge=EDGE)
        self.assertEqual([f"edge tcp 443 is not open on {V6}"], report.failures)

    def test_an_edge_closed_on_ipv6_leaves_the_scan_unproven_there(self):
        tcp = {IP4: frozenset({80, 443}), IP6: frozenset()}
        failures = _report(tcp=tcp, listening=_no_socket(), edge=EDGE).failures
        self.assertIn(f"answered on {V6}, so the scan did not reach it", failures[0])
        self.assertEqual(
            [f"edge tcp 80 is not open on {V6}", f"edge tcp 443 is not open on {V6}"],
            failures[1:],
        )


class TestEdgePorts(unittest.TestCase):
    def test_the_edge_publishes_http_and_https(self):
        self.assertEqual(frozenset({80, 443}), portscan.edge_ports())


class TestProbe(unittest.TestCase):
    def test_the_report_holds_both_addresses_their_scans_and_wildcard_listeners(self):
        report = probe(FakeDocker(), INFINITO, CLIENT, frozenset())
        self.assertEqual((IP4, IP6), (report.ipv4, report.ipv6))
        self.assertEqual({IP4: frozenset({22, 3306}), IP6: frozenset({22})}, report.tcp)
        self.assertEqual(
            {IP4: frozenset({22, 3306}), IP6: frozenset({22})}, report.listening
        )
        self.assertEqual([3478, 10000], sorted(report.udp))
        self.assertEqual(frozenset({3478, 10000}), report.udp6)
        self.assertEqual(local_band(), report.local)
        self.assertEqual(frozenset(), report.edge)

    def test_the_report_carries_the_edge_it_was_given(self):
        report = probe(FakeDocker(), INFINITO, CLIENT, frozenset({80, 443}))
        self.assertEqual(frozenset({80, 443}), report.edge)

    def test_an_uplink_without_an_ipv4_address_fails(self):
        outer = {OUTER: {"GlobalIPv6Address": V6, "IPAddress": ""}}
        with self.assertRaisesRegex(RuntimeError, f"no IPv4 address on {OUTER}"):
            probe(_docker(outer=outer), INFINITO, CLIENT, frozenset())


class TestMain(unittest.TestCase):
    def _main(self, docker: FakeDocker, *extra: str) -> tuple[int, str]:
        out = io.StringIO()
        with mock.patch.object(portscan.__main__, "run", docker), redirect_stdout(out):
            code = main(["--container", INFINITO, "--client", CLIENT, *extra])
        return code, out.getvalue()

    def test_edge_requires_the_edge_ports_on_both_addresses(self):
        code, out = self._main(FakeDocker(), "--edge")
        self.assertEqual(1, code)
        self.assertIn(f"[portscan] FAILED edge tcp 80 is not open on {V4}", out)
        self.assertIn(f"[portscan] FAILED edge tcp 443 is not open on {V6}", out)

    def test_edge_passes_when_the_edge_answers_on_both_addresses(self):
        tcp = f"{V4} 22\n{V4} 80\n{V4} 443\n{V6} 22\n{V6} 80\n{V6} 443"
        code, out = self._main(_docker(tcp=tcp), "--edge")
        self.assertEqual(0, code, out)

    def test_the_client_is_required(self):
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            main(["--container", INFINITO])

    def test_a_subset_passes(self):
        code, out = self._main(FakeDocker())
        self.assertEqual(0, code)
        self.assertIn(f"[portscan] tcp open on {V4}: 22 3306", out)
        self.assertIn(f"[portscan] tcp open on {V6}: 22", out)
        self.assertIn(f"[portscan] udp 3478: {V4} silent, {V6} silent", out)
        self.assertIn(
            "[portscan] 2 TCP ports open on IPv4, 1 on IPv6, 2 UDP ports probed, 0 failed",
            out,
        )

    def test_a_port_open_only_on_ipv6_fails(self):
        code, out = self._main(_docker(tcp=f"{V4} 22\n{V6} 22\n{V6} 9100"))
        self.assertEqual(1, code)
        self.assertIn("[portscan] FAILED tcp 9100 is open on IPv6 but not on IPv4", out)
        self.assertIn("1 failed", out)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
