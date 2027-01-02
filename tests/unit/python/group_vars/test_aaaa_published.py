# covers: group_vars/all/08_networks.yml
import unittest
from pathlib import Path
from typing import ClassVar

from ansible.plugins.filter.core import to_bool
from jinja2 import Environment, StrictUndefined, select_autoescape

from plugins.filter.aaaa_published import aaaa_published
from plugins.filter.ip_global import is_global_ip
from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml

_NETWORK_VARS = Path(PROJECT_ROOT) / "group_vars" / "all" / "08_networks.yml"

GLOBAL = "2a01:4f8::1"
NOT_GLOBAL = ("", "::1", "fd53:73a7:1db0::10", "fe80::1", "2001:db8::1")
LEGACY = ["ipv4"]
STANDARD = ["ipv6", "ipv4"]
REFUSED = {"wiki.example.org": "ConnectionRefusedError: [Errno 111] Connection refused"}


class TestAaaaPublished(unittest.TestCase):
    env: ClassVar[Environment]
    network_vars: ClassVar[dict]

    @classmethod
    def setUpClass(cls):
        cls.env = Environment(undefined=StrictUndefined, autoescape=select_autoescape())
        cls.env.filters["bool"] = to_bool
        cls.env.filters["is_global_ip"] = is_global_ip
        cls.env.filters["aaaa_published"] = aaaa_published
        cls.network_vars = load_yaml(_NETWORK_VARS)

    def _var(self, name: str, **context) -> str:
        return self.env.from_string(self.network_vars[name]).render(**context)

    def _published(self, ip6: str, families: list[str], unanswered) -> bool:
        enabled = self._var(
            "NETWORK_AAAA_ENABLED",
            networks={"internet": {"ip4": "203.0.113.10", "ip6": ip6}},
        )
        active = self._var("NETWORK_IPV6_ACTIVE", NETWORK_IP_FAMILIES=families)
        rendered = self._var(
            "NETWORK_AAAA_PUBLISHED",
            NETWORK_AAAA_ENABLED=enabled,
            NETWORK_IPV6_ACTIVE=active,
            NETWORK_IPV6_PROBE_UNANSWERED=unanswered,
        )
        return to_bool(rendered)

    def test_no_probe_has_run_before_the_dns_role_sets_one(self):
        self.assertIsNone(self.network_vars["NETWORK_IPV6_PROBE_UNANSWERED"])

    def test_legacy_publishes_a_global_address_without_a_probe(self):
        self.assertTrue(self._published(GLOBAL, LEGACY, None))

    def test_legacy_ignores_a_failed_probe(self):
        self.assertTrue(self._published(GLOBAL, LEGACY, REFUSED))

    def test_standard_publishes_a_global_address_once_every_domain_answered(self):
        self.assertTrue(self._published(GLOBAL, STANDARD, {}))

    def test_standard_withholds_without_a_probe(self):
        self.assertFalse(self._published(GLOBAL, STANDARD, None))

    def test_standard_withholds_when_a_domain_got_no_response(self):
        self.assertFalse(self._published(GLOBAL, STANDARD, REFUSED))

    def test_no_address_that_is_not_global_publishes_in_either_flavor(self):
        for ip6 in NOT_GLOBAL:
            for families in (LEGACY, STANDARD):
                with self.subTest(ip6=ip6, families=families):
                    self.assertFalse(self._published(ip6, families, {}))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
