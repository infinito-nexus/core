# covers: ansible.cfg meta/distros.yml
from __future__ import annotations

import contextlib
import io
import tempfile
import unittest
import unittest.mock as mock
from pathlib import Path

from cli.administration.inventory.validate.removed_roles import validate_removed_roles
from utils.roles import removed

ROLE = "web-app-fixture"
APP = "web-app-demo"
BOUND = f"applications.{APP}.services.fixture"


class ValidateRemovedRolesTests(unittest.TestCase):
    def setUp(self) -> None:
        patcher = mock.patch.dict(
            removed.REMOVED_ROLES,
            {ROLE: removed.RemovedRole("fixture", "docs/leave.md", "halt")},
            clear=True,
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def check(self, name: str, content: str) -> tuple[str, str]:
        """
        Args:
            name: the inventory file.
            content: what it holds.

        Returns:
            The messages in one text, and what went to stderr.
        """
        path = self.root / name
        path.write_text(content, encoding="utf-8")
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            messages = validate_removed_roles([path], str(self.root / "roles"))
        return "\n".join(messages), stderr.getvalue()

    def test_every_shape_of_an_inventory_is_read(self) -> None:
        nested = f"applications: {{{APP}: {{services: {{fixture: {{}}}}}}}}"
        cases = {
            "group in YAML": (
                "devices.yml",
                f"all: {{children: {{{ROLE}: {{}}}}}}\n",
                f"group {ROLE}",
            ),
            "group in INI": ("devices", f"[{ROLE}]\nserver\n", f"group {ROLE}"),
            "host_vars": ("server.yml", f"{nested}\n", BOUND),
            "variables of all": (
                "devices.yaml",
                f"all: {{vars: {{{nested}}}}}\n",
                BOUND,
            ),
            "variables of a host": (
                "devices.yml",
                f"all: {{hosts: {{server: {{{nested}}}}}}}\n",
                BOUND,
            ),
            "beside an unsafe value": (
                "server.yml",
                f'{nested}\nnote: !unsafe "{{{{ x }}}}"\n',
                BOUND,
            ),
            "beside a vaulted value": (
                "server.yml",
                f"{nested}\nsecret: !vault |\n  $ANSIBLE_VAULT;1.1;AES256\n  00\n",
                BOUND,
            ),
        }
        for case, (name, content, entry) in cases.items():
            with self.subTest(case=case):
                message, stderr = self.check(name, content)
                self.assertIn(f"{self.root / name}: {entry}", message)
                self.assertEqual(stderr, "")

    def test_an_entry_in_two_blocks_of_a_file_is_listed_once(self) -> None:
        block = f"{{{APP}: {{services: {{fixture: {{}}}}}}}}"
        message, _ = self.check(
            "devices.yml",
            f"applications: {block}\nall: {{vars: {{applications: {block}}}}}\n",
        )
        self.assertEqual(message.count(BOUND), 1)

    def test_an_unreadable_file_is_reported_and_does_not_hide_the_next_one(
        self,
    ) -> None:
        broken, named = self.root / "a.yml", self.root / "b.yml"
        broken.write_text("all: [", encoding="utf-8")
        named.write_text(f"all: {{children: {{{ROLE}: {{}}}}}}\n", encoding="utf-8")
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            (message,) = validate_removed_roles([broken, named], str(self.root))
        self.assertIn(str(broken), stderr.getvalue())
        self.assertIn(f"{named}: group {ROLE}", message)

    def test_an_inventory_without_the_role_gets_no_message(self) -> None:
        self.assertEqual(
            self.check("devices.yml", f"all: {{children: {{{APP}: {{}}}}}}\n"),
            ("", ""),
        )


if __name__ == "__main__":
    unittest.main()
