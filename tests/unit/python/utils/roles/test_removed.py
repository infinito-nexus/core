# covers: docs/administration/*.md
from __future__ import annotations

import tempfile
import unittest
import unittest.mock as mock
from pathlib import Path

from utils import PROJECT_ROOT
from utils.roles import removed

ROLE = "web-app-fixture"
APP = "web-app-demo"


class RemovedRoleEntriesTests(unittest.TestCase):
    def setUp(self) -> None:
        patcher = mock.patch.dict(
            removed.REMOVED_ROLES,
            {ROLE: removed.RemovedRole("fixture", "docs/leave.md", "halt")},
            clear=True,
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.roles_dir = Path(self._dir.name)

    def declare(self, role: str, services: str) -> None:
        meta = self.roles_dir / role / "meta"
        meta.mkdir(parents=True)
        (meta / "services.yml").write_text(services, encoding="utf-8")

    def entries(self, groups: list[str], applications: dict) -> list[str]:
        return removed.removed_role_entries(ROLE, groups, applications, self.roles_dir)

    def test_every_way_to_name_the_role_is_listed(self) -> None:
        self.declare(APP, "demo:\n  image: demo\n")
        self.assertEqual(
            self.entries(
                [APP, ROLE],
                {
                    ROLE: {"services": {"fixture": {"port": 1}}},
                    APP: {"services": {"fixture": {"enabled": True}}},
                },
            ),
            [
                f"group {ROLE}",
                f"applications.{ROLE}",
                f"applications.{APP}.services.fixture (switched on)",
            ],
        )

    def test_every_block_is_listed_and_only_a_used_one_is_marked(self) -> None:
        for block, mark in (
            ({"enabled": False}, ""),
            ({"shared": False}, ""),
            (None, ""),
            ({"enabled": "{{ 'web-app-fixture' in group_names }}"}, " (switched on)"),
        ):
            with self.subTest(block=block):
                self.assertEqual(
                    self.entries([], {APP: {"services": {"fixture": block}}}),
                    [f"applications.{APP}.services.fixture{mark}"],
                )

    def test_an_inventory_without_the_role_has_no_entry(self) -> None:
        self.assertEqual(
            self.entries([APP], {APP: {"services": {"demo": {"port": 1}}}, "x": None}),
            [],
        )

    def test_a_custom_role_of_the_same_name_is_no_leftover(self) -> None:
        self.declare(ROLE, "fixture:\n  image: fixture\n")
        self.assertEqual(
            self.entries([ROLE], {ROLE: {"services": {"fixture": {"port": 1}}}}), []
        )

    def test_an_empty_folder_left_by_an_update_does_not_hide_the_role(self) -> None:
        (self.roles_dir / ROLE / "files").mkdir(parents=True)
        self.assertEqual(self.entries([ROLE], {}), [f"group {ROLE}"])

    def test_a_service_the_application_ships_itself_is_no_leftover(self) -> None:
        self.declare(
            APP, "demo:\n  image: demo\nfixture:\n  image: fixture\n  enabled: true\n"
        )
        self.assertEqual(
            self.entries([APP], {APP: {"services": {"fixture": {"port": 1}}}}), []
        )

    def test_a_role_that_only_binds_to_the_service_does_not_hide_the_inventory(
        self,
    ) -> None:
        self.declare(APP, "fixture:\n  enabled: false\n  shared: false\n")
        self.assertEqual(
            self.entries([APP], {APP: {"services": {"fixture": {"enabled": True}}}}),
            [f"applications.{APP}.services.fixture (switched on)"],
        )

    def test_a_deployed_role_that_switches_the_service_on_itself_is_listed(
        self,
    ) -> None:
        self.declare(APP, "fixture:\n  enabled: true\n  shared: false\n")
        self.declare("web-app-other", "fixture:\n  enabled: false\n")
        self.assertEqual(
            self.entries([APP, "web-app-other"], {}),
            [f"roles/{APP}/meta/services.yml: fixture (switched on)"],
        )

    def test_the_message_names_all_that_is_needed_and_ends_with_the_guide(self) -> None:
        entries = ["devices.yml: group x", "host.yml: applications.x"]
        message = removed.removed_role_message(ROLE, entries)
        for part in (ROLE, "halt", *entries):
            with self.subTest(part=part):
                self.assertIn(part, message)
        self.assertTrue(message.endswith("docs/leave.md"))


class RemovedRolesTableTests(unittest.TestCase):
    def test_every_removed_role_is_gone_and_its_guide_is_there(self) -> None:
        for role, entry in removed.REMOVED_ROLES.items():
            with self.subTest(role=role):
                self.assertFalse((PROJECT_ROOT / "roles" / role).exists())
                self.assertTrue((PROJECT_ROOT / entry.guide).is_file())


if __name__ == "__main__":
    unittest.main()
