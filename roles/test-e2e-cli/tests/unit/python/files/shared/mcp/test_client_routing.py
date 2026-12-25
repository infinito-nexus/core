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


if __name__ == "__main__":
    unittest.main()
