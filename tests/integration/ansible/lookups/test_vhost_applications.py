# covers: roles/** group_vars/** plugins/** utils/** tasks/utils/constructor/variables.yml
from __future__ import annotations

import re
import unittest
from typing import ClassVar

from tests.utils.every_vhost import (
    FRONT_PROXY_ROLES,
    REDIRECT_APPLICATIONS,
    SHOWROOM,
    EveryVhost,
)

SCENARIOS = ((True, False), (True, True), (False, True))
LOGGED = re.compile(r"\$(infinito_\w+)")
DEFINED = re.compile(r"\bmap \$\w+ \$(infinito_\w+) \{")


class TestVhostApplicationsRender(unittest.TestCase):
    vhosts: ClassVar[dict[tuple[bool, bool], dict[str, str]]]
    tables: ClassVar[dict[tuple[bool, bool], dict[str, str]]]
    base_files: ClassVar[dict[str, str]]

    @classmethod
    def setUpClass(cls) -> None:
        harness = EveryVhost("ansible")
        cls.vhosts = {scenario: harness.vhosts(*scenario) for scenario in SCENARIOS}
        cls.tables = {scenario: harness.table(*scenario) for scenario in SCENARIOS}
        cls.base_files = harness.base_files(True, True, False)

    def test_no_vhost_of_any_role_is_missing_from_the_table(self) -> None:
        for scenario, vhosts in self.vhosts.items():
            table = self.tables[scenario]
            with self.subTest(tls_and_tor=scenario):
                self.assertEqual(
                    set(FRONT_PROXY_ROLES) - set(vhosts.values()), {"svc-stack"}
                )
                self.assertEqual({name: table.get(name) for name in vhosts}, vhosts)

    def test_a_showroom_project_belongs_to_the_showroom(self) -> None:
        for scenario, table in self.tables.items():
            with self.subTest(tls_and_tor=scenario):
                self.assertEqual(table[SHOWROOM], "svc-virt-showroom")

    def test_a_node_with_tor_lists_its_onion_vhosts(self) -> None:
        onions = {
            scenario: sum(name.endswith(".onion") for name in vhosts)
            for scenario, vhosts in self.vhosts.items()
        }
        self.assertEqual(onions[(True, False)], 0)
        self.assertGreater(onions[(True, True)], 0)

    def test_a_redirect_vhost_names_the_application_it_leads_to(self) -> None:
        for scenario, table in self.tables.items():
            with self.subTest(tls_and_tor=scenario):
                self.assertEqual(
                    {name: table.get(name) for name in REDIRECT_APPLICATIONS},
                    REDIRECT_APPLICATIONS,
                )

    def test_no_file_logs_a_field_that_a_later_file_defines(self) -> None:
        defined: set[str] = set()
        logged: set[str] = set()
        for path, content in self.base_files.items():
            defined.update(DEFINED.findall(content))
            for body in re.findall(r"log_format ([^;]*);", content):
                logged.update(LOGGED.findall(body))
                with self.subTest(path=path):
                    self.assertEqual(logged - defined, set())
        self.assertTrue(logged)

    def test_no_wildcard_of_an_older_configuration_reads_the_fields(self) -> None:
        nginx = self.base_files["/etc/nginx/nginx.conf"]
        folders = re.findall(r"include (\S+/)\*\.conf;", nginx)
        self.assertTrue(folders)
        named = [path for path in self.base_files if f"include {path};" in nginx]
        self.assertEqual(len(named), 1)
        self.assertNotIn(named[0].rpartition("/")[0] + "/", folders)


if __name__ == "__main__":
    unittest.main()
