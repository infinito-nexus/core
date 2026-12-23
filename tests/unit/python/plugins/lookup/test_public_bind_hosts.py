# covers: plugins/lookup/public_bind_hosts.py
from __future__ import annotations

import unittest
import unittest.mock as mock

from ansible.errors import AnsibleError

from plugins.lookup import public_bind_hosts
from plugins.lookup.public_bind_hosts import LookupModule

APP = "web-app-stalwart"
IPV4 = "203.0.113.10"
IPV6 = "2a01:4f8::10"
SUBNET6 = "fd7a:5002:655d:5c::/64"


def _run(ipv4: str, ipv6: str, subnet6: str, *, ipv6_undefined: bool = False):
    variables = {"DOCKER_PUBLIC_BIND_HOST": ipv4, "DOCKER_PUBLIC_BIND_HOST_V6": ipv6}
    if ipv6_undefined:
        del variables["DOCKER_PUBLIC_BIND_HOST_V6"]
    ctx = mock.MagicMock(templar=None, vars=variables, deployment_mode="compose")
    with (
        mock.patch.object(public_bind_hosts, "build_context", return_value=ctx),
        mock.patch.object(
            public_bind_hosts, "context_subnet6", return_value=subnet6
        ) as subnet6_of,
    ):
        result = LookupModule().run([APP], variables=variables)
    subnet6_of.assert_called_once_with(ctx, APP, "compose")
    return result


class TestPublicBindHosts(unittest.TestCase):
    def test_legacy_publishes_on_ipv4_only(self):
        self.assertEqual([[IPV4]], _run(IPV4, "", ""))

    def test_an_ipv4_only_network_publishes_on_ipv4_only(self):
        self.assertEqual([[IPV4]], _run(IPV4, IPV6, ""))

    def test_a_dual_stack_network_publishes_on_both_families(self):
        self.assertEqual([[IPV4, IPV6]], _run(IPV4, IPV6, SUBNET6))

    def test_inside_a_container_every_ipv6_interface_is_published(self):
        self.assertEqual([[IPV4, "::"]], _run(IPV4, "::", SUBNET6))

    def test_an_address_that_is_not_global_ipv6_is_refused(self):
        for ipv6 in ("::1", "fd00::1", "fe80::1", "2001:db8::1", IPV4):
            with self.subTest(ipv6=ipv6), self.assertRaises(AnsibleError):
                _run(IPV4, ipv6, SUBNET6)

    def test_an_empty_ipv4_host_is_refused(self):
        with self.assertRaises(AnsibleError):
            _run("", IPV6, SUBNET6)

    def test_an_undefined_ipv6_host_is_refused(self):
        with self.assertRaises(AnsibleError):
            _run(IPV4, "", SUBNET6, ipv6_undefined=True)

    def test_the_lookup_takes_exactly_one_application_id(self):
        for terms in ([], [APP, APP], [""]):
            with self.subTest(terms=terms), self.assertRaises(AnsibleError):
                LookupModule().run(terms, variables={})


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
