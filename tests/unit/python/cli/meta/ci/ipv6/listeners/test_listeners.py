# covers: cli/meta/ci/ipv6/listeners/__main__.py
from __future__ import annotations

import io
import sys
import unittest
import unittest.mock as mock
from contextlib import redirect_stdout
from ipaddress import IPv4Address, ip_address

from cli.meta.ci.ipv6.listeners import missing_twins, parse
from cli.meta.ci.ipv6.listeners.__main__ import main

ANY4 = str(IPv4Address(0))

HEADER = (
    "  sl  local_address rem_address   st tx_queue rx_queue tr tm->when "
    "retrnsmt   uid  timeout inode"
)
TAIL = "00000000:00000000 00:00000000 00000000     0        0 4242 1"


def _hex(address: str) -> str:
    packed = ip_address(address).packed
    return "".join(
        f"{int.from_bytes(packed[i : i + 4], sys.byteorder):08X}"
        for i in range(0, len(packed), 4)
    )


def _rows(container: str, *sockets: tuple[str, str, int, str]) -> list[str]:
    rows = [f"{container} {table} {HEADER}" for table in ("tcp", "tcp6", "udp", "udp6")]
    for number, (table, address, port, state) in enumerate(sockets):
        remote = _hex("::" if table.endswith("6") else ANY4)
        rows.append(
            f"{container} {table}    {number}: {_hex(address)}:{port:04X} "
            f"{remote}:0000 {state} {TAIL}"
        )
    return rows


def _missing(*sockets: tuple[str, str, int, str]) -> list[str]:
    _, listeners = parse(_rows("app", *sockets))
    return [str(item) for item in missing_twins(listeners)]


class TestParse(unittest.TestCase):
    @unittest.skipUnless(sys.byteorder == "little", "the row is a little-endian host's")
    def test_a_little_endian_proc_row_reads_as_its_address_and_port(self):
        row = f"db tcp    0: 0100007F:0CEA 00000000:0000 0A {TAIL}"
        _, listeners = parse([row])
        self.assertEqual(["tcp 127.0.0.1:3306"], [str(item) for item in listeners])

    def test_both_families_and_protocols_are_read(self):
        _, listeners = parse(
            _rows(
                "app",
                ("tcp", "10.192.7.2", 80, "0A"),
                ("tcp6", "fd3f:6fa1:8374:7::2", 80, "0A"),
                ("udp", "10.192.7.2", 53, "07"),
                ("udp6", "::", 53, "07"),
            )
        )
        self.assertEqual(
            [
                "tcp 10.192.7.2:80",
                "tcp [fd3f:6fa1:8374:7::2]:80",
                "udp 10.192.7.2:53",
                "udp [::]:53",
            ],
            sorted(str(item) for item in listeners),
        )

    def test_a_tcp_socket_that_does_not_listen_is_no_listener(self):
        _, listeners = parse(_rows("app", ("tcp", "10.192.7.2", 80, "01")))
        self.assertEqual([], listeners)

    def test_a_udp_client_socket_on_an_ephemeral_port_is_no_listener(self):
        _, listeners = parse(_rows("app", ("udp", "10.192.7.2", 45000, "07")))
        self.assertEqual([], listeners)

    def test_a_container_without_listeners_is_still_probed(self):
        containers, listeners = parse(_rows("idle"))
        self.assertEqual({"idle"}, containers)
        self.assertEqual([], listeners)

    def test_an_unknown_table_is_refused(self):
        with self.assertRaises(ValueError):
            parse([f"app raw    0: 00000000:0050 00000000:0000 07 {TAIL}"])


class TestMissingTwins(unittest.TestCase):
    def test_an_ipv4_wildcard_with_an_ipv6_wildcard_twin_passes(self):
        self.assertEqual(
            [], _missing(("tcp", ANY4, 80, "0A"), ("tcp6", "::", 80, "0A"))
        )

    def test_an_ipv4_wildcard_alone_is_reported(self):
        self.assertEqual([f"tcp {ANY4}:5432"], _missing(("tcp", ANY4, 5432, "0A")))

    def test_a_twin_on_the_container_ula_passes(self):
        self.assertEqual(
            [],
            _missing(
                ("tcp", "10.192.7.2", 8080, "0A"),
                ("tcp6", "fd3f:6fa1:8374:7::2", 8080, "0A"),
            ),
        )

    def test_a_twin_on_loopback_link_local_or_mapped_does_not_count(self):
        for twin in ("::1", "fe80::42:aff:fe00:2", "::ffff:10.192.7.2"):
            with self.subTest(twin=twin):
                self.assertEqual(
                    ["tcp 10.192.7.2:8080"],
                    _missing(
                        ("tcp", "10.192.7.2", 8080, "0A"), ("tcp6", twin, 8080, "0A")
                    ),
                )

    def test_a_twin_on_another_protocol_or_port_does_not_count(self):
        self.assertEqual(
            ["udp 10.192.7.2:53"],
            _missing(("udp", "10.192.7.2", 53, "07"), ("tcp6", "::", 53, "0A")),
        )
        self.assertEqual(
            ["tcp 10.192.7.2:80"],
            _missing(("tcp", "10.192.7.2", 80, "0A"), ("tcp6", "::", 8080, "0A")),
        )

    def test_a_twin_in_another_container_does_not_count(self):
        _, listeners = parse(
            _rows("app", ("tcp", "10.192.7.2", 80, "0A"))
            + _rows("proxy", ("tcp6", "::", 80, "0A"))
        )
        self.assertEqual(
            ["app tcp 10.192.7.2:80"],
            [f"{item.container} {item}" for item in missing_twins(listeners)],
        )

    def test_loopback_listeners_need_no_twin(self):
        self.assertEqual(
            [],
            _missing(("tcp", "127.0.0.1", 9000, "0A"), ("udp", "127.0.0.11", 53, "07")),
        )


class TestMain(unittest.TestCase):
    def _main(self, rows: list[str]) -> tuple[int, str]:
        out = io.StringIO()
        with (
            mock.patch.object(sys, "stdin", io.StringIO("\n".join(rows) + "\n")),
            redirect_stdout(out),
        ):
            code = main([])
        return code, out.getvalue()

    def test_a_missing_twin_fails_and_names_the_socket(self):
        code, out = self._main(_rows("app", ("tcp", "10.192.7.2", 80, "0A")))
        self.assertEqual(1, code)
        self.assertIn("[listeners] no IPv6 twin: app tcp 10.192.7.2:80", out)
        self.assertIn("1 dual-stack containers, 1 IPv4 listeners without", out)

    def test_twinned_listeners_pass_and_are_listed(self):
        code, out = self._main(
            _rows("app", ("tcp", "10.192.7.2", 80, "0A"), ("tcp6", "::", 80, "0A"))
        )
        self.assertEqual(0, code)
        self.assertIn("[listeners] app: tcp 10.192.7.2:80, tcp [::]:80", out)

    def test_no_dual_stack_container_passes(self):
        code, out = self._main([])
        self.assertEqual(0, code)
        self.assertIn("0 dual-stack containers, 0 IPv4 listeners", out)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
