import unittest
from pathlib import Path
from typing import ClassVar

from ansible.plugins.filter.core import to_bool
from jinja2 import Environment, StrictUndefined, select_autoescape

from plugins.filter.ip_global import is_global_ip
from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml, load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

_NETWORK_VARS = Path(PROJECT_ROOT) / "group_vars" / "all" / "08_networks.yml"
_APEX_TASKS = Path(PROJECT_ROOT) / "roles" / "sys-svc-dns" / "tasks" / "01_apex.yml"
_WILDCARD_VARS = (
    Path(PROJECT_ROOT) / "roles" / "sys-dns-wildcards" / ROLE_FILE_VARS_MAIN
)


class TestAaaaEnabled(unittest.TestCase):
    env: ClassVar[Environment]
    source: ClassVar[str]

    @classmethod
    def setUpClass(cls):
        cls.env = Environment(undefined=StrictUndefined, autoescape=select_autoescape())
        cls.env.filters["bool"] = to_bool
        cls.env.filters["is_global_ip"] = is_global_ip
        cls.source = load_yaml(_NETWORK_VARS)["NETWORK_AAAA_ENABLED"]

    def _render(self, ip6: str) -> str:
        return self.env.from_string(self.source).render(
            NETWORK_IPV6_ENABLED=False,
            networks={"internet": {"ip4": "203.0.113.10", "ip6": ip6}},
        )

    def test_a_global_address_publishes(self):
        self.assertEqual(
            "True",
            self._render("2a01:4f8::1"),
            "hosts publishing AAAA on main must keep publishing it until the flavor switch exists",
        )

    def test_no_address_that_is_not_global_publishes(self):
        for ip6 in (
            "",
            "::1",
            "fd00::1",
            "fe80::1",
            "2001:db8::1",
            "::ffff:91.198.174.192",
        ):
            with self.subTest(ip6=ip6):
                self.assertEqual("False", self._render(ip6))

    def test_the_apex_aaaa_task_is_gated(self):
        tasks = [
            task
            for task in load_yaml_any(str(_APEX_TASKS))
            if task["community.general.cloudflare_dns"]["type"] == "AAAA"
        ]
        self.assertEqual(len(tasks), 1)
        self.assertEqual(tasks[0]["when"], ["NETWORK_AAAA_ENABLED | bool"])

    def test_the_wildcards_follow_the_same_gate(self):
        source = read_text(str(_WILDCARD_VARS))
        self.assertIn("ipv6_enabled=(NETWORK_AAAA_ENABLED | bool)", source)
        self.assertNotIn("ipv6_enabled=true", source)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
