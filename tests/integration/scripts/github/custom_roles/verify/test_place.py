from __future__ import annotations

import unittest

from tests.integration.scripts.github.custom_roles.verify._checkout import Checkout
from utils.roles.mapping import ROLE_FILE_TASKS_MAIN

ROLE = "web-app-notesexample"


class TestPlace(unittest.TestCase):
    def setUp(self) -> None:
        self.checkout = Checkout(self)
        self.repository = self.checkout.base / "role-repository"
        tasks = self.repository / "roles" / ROLE / ROLE_FILE_TASKS_MAIN
        tasks.parent.mkdir(parents=True)
        tasks.write_text("---\n", encoding="utf-8")

    def place(self, role: str):
        return self.checkout.run("place.sh", str(self.repository), role)

    def test_the_role_lands_under_core_roles(self):
        self.assertEqual(0, self.place(ROLE).returncode)
        placed = self.checkout.root / "roles" / ROLE / ROLE_FILE_TASKS_MAIN
        self.assertTrue(placed.is_file())

    def test_a_role_core_holds_already_stops_without_copying(self):
        taken = self.checkout.root / "roles" / ROLE
        taken.mkdir()
        self.assertEqual(1, self.place(ROLE).returncode)
        self.assertEqual([], list(taken.iterdir()))

    def test_a_role_the_repository_lacks_stops(self):
        self.assertEqual(1, self.place("web-app-other").returncode)
        self.assertEqual([], list((self.checkout.root / "roles").iterdir()))

    def test_a_name_that_leaves_roles_stops(self):
        for role in ("../escape", f"{ROLE}/tasks", ""):
            with self.subTest(role=role):
                self.assertEqual(1, self.place(role).returncode)
        self.assertEqual([], list((self.checkout.root / "roles").iterdir()))


if __name__ == "__main__":
    unittest.main()
