"""When the routing probe accepts an MCP endpoint and which reason it gives else."""

from __future__ import annotations

import importlib.util
import socket
import unittest
from unittest.mock import patch

from . import PROJECT_ROOT

_SPEC = importlib.util.spec_from_file_location(
    "probe_client_routing",
    PROJECT_ROOT / "roles/test-e2e-cli/files/shared/mcp/client_routing.py",
)
probe = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(probe)

_SUBNETS = probe.attached_subnets(
    {
        "client": {"IPAddress": "10.1.2.3", "IPPrefixLen": 24},
        "detached": {"IPAddress": "", "IPPrefixLen": 0},
    }
)
_ENDPOINT = {"id": "svc-db-alpha", "host": "alpha", "port": "8080"}


class TestCheck(unittest.TestCase):
    def _check(self, address: str, connect):
        """
        Args:
            address: what the endpoint's name resolves to.
            connect: return value or side effect of the connection attempt.

        Returns:
            The probe's reason and the mocked connection.
        """
        found = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, 8080))]
        with (
            patch.object(probe.socket, "getaddrinfo", return_value=found),
            patch.object(
                probe.socket, "create_connection", side_effect=connect
            ) as dial,
        ):
            return probe.check("web-app-alpha", _ENDPOINT, _SUBNETS), dial

    def test_an_endpoint_in_the_clients_network_passes(self) -> None:
        reason, dial = self._check("10.1.2.9", lambda *_: socket.socket())
        self.assertIsNone(reason)
        self.assertEqual(("10.1.2.9", 8080), dial.call_args.args[0])

    def test_an_address_outside_is_rejected_without_a_connection(self) -> None:
        reason, dial = self._check("10.9.9.9", lambda *_: socket.socket())
        self.assertIn("10.9.9.9", reason)
        dial.assert_not_called()

    def test_a_refused_connection_names_the_port(self) -> None:
        reason, _ = self._check("10.1.2.9", ConnectionRefusedError("refused"))
        self.assertIn("8080", reason)

    def test_an_unknown_name_is_a_reason_and_no_crash(self) -> None:
        with patch.object(probe.socket, "getaddrinfo", side_effect=socket.gaierror):
            self.assertIn("alpha", probe.check("web-app-alpha", _ENDPOINT, _SUBNETS))


class TestBothFamilies(unittest.TestCase):
    SUBNETS = probe.attached_subnets(
        {
            "client": {
                "IPAddress": "10.1.2.3",
                "IPPrefixLen": 24,
                "GlobalIPv6Address": "fd12:3456:789a:1::3",
                "GlobalIPv6PrefixLen": 64,
            },
        }
    )

    def _check(self, addresses: tuple[str, ...], refused: tuple[str, ...]):
        """
        Args:
            addresses: what the endpoint's name resolves to.
            refused: the addresses that refuse a connection.

        Returns:
            The probe's reason, the dialled addresses and the resolver call.
        """

        def connect(target, _timeout):
            if target[0] in refused:
                raise ConnectionRefusedError("refused")
            return socket.socket()

        found = [
            (family, socket.SOCK_STREAM, 6, "", (address, 8080))
            for address in addresses
            for family in [socket.AF_INET6 if ":" in address else socket.AF_INET]
        ]
        with (
            patch.object(probe.socket, "getaddrinfo", return_value=found) as resolve,
            patch.object(
                probe.socket, "create_connection", side_effect=connect
            ) as dial,
        ):
            reason = probe.check("web-app-alpha", _ENDPOINT, self.SUBNETS)
        return reason, [call.args[0][0] for call in dial.call_args_list], resolve

    def test_every_address_is_dialled(self) -> None:
        reason, dialled, _ = self._check(("10.1.2.9", "fd12:3456:789a:1::9"), ())
        self.assertIsNone(reason)
        self.assertEqual(["10.1.2.9", "fd12:3456:789a:1::9"], dialled)

    def test_a_working_ipv4_address_does_not_hide_a_refused_ipv6_one(self) -> None:
        reason, _, _ = self._check(
            ("10.1.2.9", "fd12:3456:789a:1::9"), ("fd12:3456:789a:1::9",)
        )
        self.assertIn("fd12:3456:789a:1::9", reason)

    def test_an_ipv6_address_outside_is_rejected(self) -> None:
        reason, dialled, _ = self._check(("10.1.2.9", "2001:db8::9"), ())
        self.assertIn("REJECTED alpha resolves to 2001:db8::9,", reason)
        self.assertEqual([], dialled)

    def test_only_families_the_client_holds_are_resolved(self) -> None:
        _, _, resolve = self._check(("10.1.2.9",), ())
        self.assertEqual(socket.AI_ADDRCONFIG, resolve.call_args.kwargs["flags"])
        self.assertNotIn("family", resolve.call_args.kwargs)


if __name__ == "__main__":
    unittest.main()
