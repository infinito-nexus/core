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

    def test_comments_behind_a_retired_entry_stay(self) -> None:
        retired = "  wazuh-wui:\n    password: !vault |\n      $ANSIBLE_VAULT;1.1;AES256\n      6162\n"
        second = "  web-app-wazuh-api:\n    uid: 2107\n"
        kept = "  alice:\n    uid: 1\n"
        behind = "  # about alice\n\n"
        section = "\n# about the networks\nnetworks: {}\n"
        cases = {
            "in front": (retired + behind + kept, behind + kept),
            "both": (retired + behind + second + behind + kept, behind * 2 + kept),
            "last": (kept + retired, kept),
        }
        for name, (before, after) in cases.items():
            with self.subTest(name):
                _, _, written = self._run(f"users:\n{before}{section}")
                self.assertEqual(f"users:\n{after}{section}", written)
        with self.subTest("only"):
            _, _, written = self._run(f"users:\n{retired}{section}")
            self.assertEqual({}, load_document(self.host_vars)["users"])
            self.assertIn("# about the networks", written)
        with self.subTest("flow style"):
            _, _, written = self._run("users: {wazuh-wui: {uid: 1}, alice: {uid: 2}}\n")
            self.assertEqual("users: {alice: {uid: 2}}\n", written)

    def test_no_other_value_changes_with_a_retired_entry(self) -> None:
        vaulted = "  alice:\n    password: !vault |\n      $ANSIBLE_VAULT;1.1;AES256\n      6162\n"
        cases = {
            "deep comment": f"{vaulted}  wazuh-wui:\n    uid: 1\n      # deep\n",
            "comment in a block": f"{vaulted}  wazuh-wui:\n    note: |\n      a\n      # b\n",
            "blank lines": "  alice:\n    note: |+\n      a\n  wazuh-wui:\n    uid: 1\n\n\n",
            "anchor": "  wazuh-wui: &svc\n    uid: 1\n  alice: *svc\n",
            "sequence": "  wazuh-wui:\n  - a\n  alice:\n    uid: 1\n",
        }
        for name, users in cases.items():
            with self.subTest(name):
                text = f"users:\n{users}  bob:\n    uid: 2\n"
                self.host_vars.write_text(text, encoding="utf-8")
                expected = load_document(self.host_vars)["users"]
                del expected["wazuh-wui"]
                _, removed, _ = self._run(text)
                self.assertEqual(["wazuh-wui"], removed)
                written = load_document(self.host_vars)["users"]
                self.assertEqual(list(expected), list(written))
                for user, entry in expected.items():
                    self.assertEqual(
                        {key: str(value) for key, value in entry.items()},
                        {key: str(value) for key, value in written[user].items()},
                    )


if __name__ == "__main__":
    unittest.main()
