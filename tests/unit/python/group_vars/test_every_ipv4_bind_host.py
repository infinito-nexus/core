# covers: group_vars/all/00_general.yml group_vars/all/08_networks.yml
import socket
import unittest
from pathlib import Path

from ansible.plugins.filter.core import to_bool
from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml

_GROUP_VARS = Path(PROJECT_ROOT) / "group_vars" / "all"


class TestEveryIpv4BindHost(unittest.TestCase):
    def _render(self, families: list[str]) -> str:
        env = Environment(undefined=StrictUndefined, autoescape=select_autoescape())
        env.filters["bool"] = to_bool
        active = load_yaml(_GROUP_VARS / "08_networks.yml")["NETWORK_IPV6_ACTIVE"]
        source = load_yaml(_GROUP_VARS / "00_general.yml")[
            "DOCKER_EVERY_IPV4_BIND_HOST"
        ]
        return env.from_string(source).render(
            NETWORK_IPV6_ACTIVE=env.from_string(active).render(
                NETWORK_IP_FAMILIES=families
            )
        )

    def test_legacy_renders_empty(self):
        self.assertEqual("", self._render(["ipv4"]))

    def test_standard_names_every_ipv4_interface(self):
        self.assertEqual(
            socket.inet_ntoa(bytes(4)),
            self._render(["ipv6", "ipv4"]),
        )


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
