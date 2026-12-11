from __future__ import annotations

import unittest
import unittest.mock as mock
from ipaddress import IPv4Address, ip_address

from ansible.errors import AnsibleError

from plugins.lookup import bind_any
from plugins.lookup.bind_any import LookupModule

APP = "web-app-openbao"
SUBNET6 = "fd7a:5002:655d:5c::/64"
ANY4 = str(IPv4Address(0))


def _run(subnet6: str, *terms, mode: str = "compose"):
    ctx = mock.MagicMock(templar=None, vars={}, deployment_mode=mode)
    with (
        mock.patch.object(bind_any, "build_context", return_value=ctx),
        mock.patch.object(bind_any, "context_subnet6", return_value=subnet6) as of,
    ):
        result = LookupModule().run([APP, *terms], variables={})
    of.assert_called_once_with(ctx, APP, mode)
    return result


class TestBindAny(unittest.TestCase):
    def _assert_wildcard(self, result: list[str], version: int) -> None:
        self.assertEqual(1, len(result))
        address = ip_address(result[0])
        self.assertTrue(address.is_unspecified)
        self.assertEqual(version, address.version)

    def test_an_ipv4_only_network_binds_the_ipv4_wildcard(self):
        self._assert_wildcard(_run(""), 4)

    def test_a_dual_stack_network_binds_the_ipv6_wildcard(self):
        self.assertEqual(["::"], _run(SUBNET6))

    def test_the_deployment_mode_reaches_the_dual_stack_gate(self):
        self._assert_wildcard(_run(SUBNET6, mode="swarm"), 6)

    def test_a_port_joins_the_ipv4_wildcard_as_is(self):
        self.assertEqual([f"{ANY4}:8200"], _run("", 8200))

    def test_a_port_joins_the_ipv6_wildcard_in_brackets(self):
        self.assertEqual(["[::]:8200"], _run(SUBNET6, "8200"))

    def test_a_term_that_is_no_port_is_refused(self):
        for port in ("0", "65536", "http", "-1", ""):
            with self.subTest(port=port), self.assertRaisesRegex(AnsibleError, "port"):
                LookupModule().run([APP, port], variables={})

    def test_a_missing_family_variable_is_refused_with_the_lookup_name(self):
        ctx = mock.MagicMock(templar=None, vars={}, deployment_mode="compose")
        with (
            mock.patch.object(bind_any, "build_context", return_value=ctx),
            mock.patch.object(
                bind_any,
                "context_subnet6",
                side_effect=AnsibleError("NETWORK_IP_FAMILIES is required"),
            ),
            self.assertRaisesRegex(AnsibleError, r"^bind_any: NETWORK_IP_FAMILIES"),
        ):
            LookupModule().run([APP], variables={})

    def test_the_lookup_takes_an_application_id_and_at_most_a_port(self):
        for terms in ([], [APP, 80, 80], [""]):
            with self.subTest(terms=terms), self.assertRaises(AnsibleError):
                LookupModule().run(terms, variables={})


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
