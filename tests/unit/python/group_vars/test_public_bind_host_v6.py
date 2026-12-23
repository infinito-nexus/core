# covers: group_vars/all/00_general.yml group_vars/all/08_networks.yml
import unittest
from pathlib import Path
from typing import ClassVar

from ansible.plugins.filter.core import to_bool
from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml

_GROUP_VARS = Path(PROJECT_ROOT) / "group_vars" / "all"
_NETWORKS = {"internet": {"ip4": "203.0.113.10", "ip6": "2a01:4f8::1"}}


class TestPublicBindHostV6(unittest.TestCase):
    env: ClassVar[Environment]
    source: ClassVar[str]
    active: ClassVar[str]

    @classmethod
    def setUpClass(cls):
        cls.env = Environment(undefined=StrictUndefined, autoescape=select_autoescape())
        cls.env.filters["bool"] = to_bool
        cls.source = load_yaml(_GROUP_VARS / "00_general.yml")[
            "DOCKER_PUBLIC_BIND_HOST_V6"
        ]
        cls.active = load_yaml(_GROUP_VARS / "08_networks.yml")["NETWORK_IPV6_ACTIVE"]

    def _render(self, families: list[str], *, in_container: bool) -> str:
        active = self.env.from_string(self.active).render(NETWORK_IP_FAMILIES=families)
        return self.env.from_string(self.source).render(
            NETWORK_IPV6_ACTIVE=active,
            DOCKER_IN_CONTAINER=in_container,
            networks=_NETWORKS,
        )

    def test_legacy_renders_empty(self):
        for in_container in (False, True):
            with self.subTest(in_container=in_container):
                self.assertEqual("", self._render(["ipv4"], in_container=in_container))

    def test_standard_binds_the_host_ipv6_address(self):
        self.assertEqual(
            "2a01:4f8::1", self._render(["ipv6", "ipv4"], in_container=False)
        )

    def test_standard_in_a_container_binds_every_ipv6_interface(self):
        self.assertEqual("::", self._render(["ipv6", "ipv4"], in_container=True))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
