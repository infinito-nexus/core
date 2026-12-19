import unittest
from pathlib import Path
from typing import ClassVar

from ansible.plugins.filter.core import to_bool
from jinja2 import Environment, StrictUndefined, select_autoescape

from plugins.filter.on_off import on_off
from utils.cache.files import PROJECT_ROOT, iter_project_files_with_content
from utils.cache.yaml import load_yaml

_NETWORK_VARS = Path(PROJECT_ROOT) / "group_vars" / "all" / "08_networks.yml"
_RETIRED = "NETWORK_IPV6_" + "ENABLED"
_SCANNED = (".yml", ".yaml", ".j2", ".py", ".md", ".json", ".sh", ".env")


class TestIpFamilies(unittest.TestCase):
    env: ClassVar[Environment]
    vars: ClassVar[dict]

    @classmethod
    def setUpClass(cls):
        cls.env = Environment(undefined=StrictUndefined, autoescape=select_autoescape())
        cls.env.filters["bool"] = to_bool
        cls.env.filters["on_off"] = on_off
        cls.vars = load_yaml(_NETWORK_VARS)

    def _render(self, name: str, families: list[str]) -> str:
        context = {"NETWORK_IP_FAMILIES": families}
        context["NETWORK_IPV6_ACTIVE"] = self.env.from_string(
            self.vars["NETWORK_IPV6_ACTIVE"]
        ).render(context)
        context["NETWORK_RESOLVER_IPV6"] = self.env.from_string(
            self.vars["NETWORK_RESOLVER_IPV6"]
        ).render(context)
        return context[name]

    def test_the_shipped_flavor_is_legacy_without_a_ula(self):
        self.assertEqual(self.vars["NETWORK_IP_FAMILIES"], ["ipv4"])
        self.assertEqual(self.vars["NETWORK_ULA_PREFIX"], "")

    def test_legacy_keeps_the_values_main_renders(self):
        self.assertEqual(self._render("NETWORK_IPV6_ACTIVE", ["ipv4"]), "False")
        self.assertEqual(self._render("NETWORK_RESOLVER_IPV6", ["ipv4"]), "off")

    def test_standard_turns_ipv6_on(self):
        self.assertEqual(self._render("NETWORK_IPV6_ACTIVE", ["ipv6", "ipv4"]), "True")
        self.assertEqual(self._render("NETWORK_RESOLVER_IPV6", ["ipv6", "ipv4"]), "on")

    def test_the_retired_switch_is_referenced_nowhere(self):
        holders = [
            path
            for path, content in iter_project_files_with_content(
                extensions=_SCANNED, exclude_dirs=("requirements", "locale")
            )
            if _RETIRED in content
        ]
        self.assertEqual(holders, [], f"{_RETIRED} is still referenced")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
