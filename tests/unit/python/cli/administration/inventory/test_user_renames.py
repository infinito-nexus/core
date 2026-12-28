# covers: cli/administration/inventory/ruamel_io.py cli/administration/inventory/user_renames.py
from __future__ import annotations

import io
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from cli.administration.inventory.ruamel_io import load_document
from cli.administration.inventory.user_renames import (
    migrate_user_keys,
    remove_retired_users,
)

VAULTED = (
    "users:\n"
    "  administrator: {}\n"
    "  web-app-semaphore-breakglass:\n"
    "    password: !vault |\n"
    "      $ANSIBLE_VAULT;1.1;AES256\n"
    "      36613066303561353835\n"
    "    email: ops@example.org\n"
)


class TestMigrateUserKeys(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.host_vars = Path(tmp.name) / "host.yml"

    def _written(self) -> str:
        with self.host_vars.open(encoding="utf-8") as handle:
            return handle.read()

    def _migrate(self, text: str) -> tuple[list[str], str, str]:
        self.host_vars.write_text(text, encoding="utf-8")
        out = io.StringIO()
        with redirect_stdout(out):
            moved = migrate_user_keys(self.host_vars)
        return moved, self._written(), out.getvalue()

    def test_the_vaulted_entry_moves_to_the_new_key(self) -> None:
        moved, _, printed = self._migrate(VAULTED)
        users = load_document(self.host_vars)["users"]
        self.assertEqual(["web-app-semaphore-breakglass"], moved)
        self.assertNotIn("web-app-semaphore-breakglass", users)
        self.assertEqual(
            "!vault", getattr(users["breakglass-admin"]["password"], "tag", None)
        )
        self.assertIn(
            "36613066303561353835", str(users["breakglass-admin"]["password"])
        )
        self.assertEqual("ops@example.org", users["breakglass-admin"]["email"])
        self.assertEqual("", printed)

    def test_a_second_run_changes_nothing(self) -> None:
        self._migrate(VAULTED)
        first = self._written()
        moved, second, _ = self._migrate(first)
        self.assertEqual([], moved)
        self.assertEqual(first, second)

    def test_both_keys_present_is_refused_without_touching_the_file(self) -> None:
        text = VAULTED + "  breakglass-admin:\n    email: new@example.org\n"
        self.host_vars.write_text(text, encoding="utf-8")
        with self.assertRaises(SystemExit) as raised:
            migrate_user_keys(self.host_vars)
        self.assertIn("users.web-app-semaphore-breakglass", str(raised.exception))
        self.assertIn("users.breakglass-admin", str(raised.exception))
        self.assertNotIn("36613066303561353835", str(raised.exception))
        self.assertEqual(text, self._written())

    def test_an_inventory_without_a_renamed_key_is_left_alone(self) -> None:
        text = "users:\n  web-app-other-breakglass: {email: x@example.org}\n"
        moved, after, _ = self._migrate(text)
        self.assertEqual([], moved)
        self.assertEqual(text, after)


class TestRemoveRetiredUsers(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.host_vars = Path(tmp.name) / "host.yml"

    def _run(self, text: str) -> tuple[list[str], list[str], str]:
        self.host_vars.write_text(text, encoding="utf-8")
        moved = migrate_user_keys(self.host_vars)
        removed = remove_retired_users(self.host_vars)
        with self.host_vars.open(encoding="utf-8") as handle:
            return moved, removed, handle.read()

    def test_the_account_wazuh_5_does_not_know_leaves_the_inventory(self) -> None:
        for key in ("web-app-wazuh-api", "wazuh-wui"):
            with self.subTest(key):
                moved, removed, _ = self._run(f"{VAULTED}  {key}:\n    uid: 2107\n")
                self.assertEqual(["web-app-semaphore-breakglass"], moved)
                self.assertEqual([key], removed)
                self.assertEqual(
                    {"administrator", "breakglass-admin"},
                    set(load_document(self.host_vars)["users"]),
                )

    def test_an_inventory_without_a_retired_key_is_left_alone(self) -> None:
        for text in ("users:\n  wazuh: {uid: 2107}\n", "networks: {}\n"):
            with self.subTest(text):
                self.assertEqual(([], [], text), self._run(text))


if __name__ == "__main__":
    unittest.main()
