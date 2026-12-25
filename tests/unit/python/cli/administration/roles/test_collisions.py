# covers: cli/administration/roles/collisions.py utils/roles/custom.py
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from cli.administration.roles.collisions import (
    entity_collisions,
    in_tree_roles,
    official_collisions,
)
from utils.roles.custom import MARKER_FILE, MARKER_HEADER


class TestCollisions(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.roles_dir = Path(tmp.name)
        for name in ("web-app-demo", "web-app-cst-old", "web-app-pulled"):
            (self.roles_dir / name).mkdir()
        (self.roles_dir / "README.md").write_text("", encoding="utf-8")
        (self.roles_dir / "web-app-pulled" / MARKER_FILE).write_text(
            f"{MARKER_HEADER}\nrole: web-app-pulled\n", encoding="utf-8"
        )

    def test_a_pulled_role_and_a_file_are_no_in_tree_roles(self) -> None:
        self.assertEqual(["web-app-demo"], in_tree_roles(self.roles_dir))

    def test_an_in_tree_role_wins_by_name_and_by_entity(self) -> None:
        by_name, by_entity = entity_collisions(
            ["web-svc-demo", "web-app-demo", "web-app-pulled"], self.roles_dir
        )
        self.assertTrue(by_name.startswith("web-app-demo: "))
        self.assertTrue(by_entity.startswith("web-svc-demo: "))

    def test_an_official_role_wins_except_over_its_deprecated_name(self) -> None:
        listed = ["web-app-demo", "web-app-cst-old"]
        self.assertEqual([], official_collisions(["web-app-cst-old"], listed))
        self.assertEqual([], official_collisions(["web-app-other"], listed))
        (error,) = official_collisions(["web-svc-demo"], listed)
        self.assertTrue(error.startswith("web-svc-demo: "))


if __name__ == "__main__":
    unittest.main()
