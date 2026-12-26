# covers: cli/administration/inventory/provision/** cli/administration/inventory/ruamel_io.py cli/administration/inventory/user_renames.py
from __future__ import annotations

import io
import shlex
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout
from importlib import import_module
from pathlib import Path
from unittest.mock import DEFAULT, patch

from cli.administration.inventory.ruamel_io import load_document
from cli.administration.inventory.user_renames import (
    MIGRATION_COMMAND,
    migrate_user_keys,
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


class TestMigrationCommand(unittest.TestCase):
    HOST = "server.example.org"
    ROLE = "web-app-semaphore"

    def _every_role(self, *, host: str, **_kwargs) -> dict:
        groups = (self.ROLE, "web-app-other")
        return {"all": {"children": {g: {"hosts": {host: {}}} for g in groups}}}

    def _run(self, inventory_dir: Path, scratch: Path, vault: Path) -> None:
        command = MIGRATION_COMMAND
        for placeholder, value in {
            "<inventory_dir>": inventory_dir,
            "<scratch copy of the inventory file>": scratch,
            "<host>": self.HOST,
            "<vault password file>": vault,
            "<comma-separated application ids>": self.ROLE,
        }.items():
            command = command.replace(placeholder, str(value))
        words = shlex.split(command)
        subcommand = import_module(".".join(["cli", *words[1:4], "cli"]))
        with (
            patch.multiple(
                subcommand,
                generate_dynamic_inventory=self._every_role,
                ensure_become_password=DEFAULT,
                generate_user_passwords=DEFAULT,
                generate_credentials_for_roles=DEFAULT,
                reconcile_services_disabled_from_env=DEFAULT,
                apply_services_disabled_from_env=DEFAULT,
                apply_network_mode_from_env=DEFAULT,
                apply_tor_node_onion=DEFAULT,
                apply_email_policy=DEFAULT,
            ),
            redirect_stdout(io.StringIO()),
        ):
            subcommand.main(words[4:])

    def _files(self, *folders: Path) -> dict[str, str]:
        return {
            str(path): path.read_text(encoding="utf-8")  # nocheck: cache-read tempdir
            for folder in folders
            for path in folder.iterdir()
            if path.is_file()
        }

    def test_it_moves_the_key_of_the_named_host_and_adds_nothing_else(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            inventory_dir, vault = Path(tmp) / "inventory", Path(tmp) / "vault"
            inventory_file = inventory_dir / "servers.yml"
            host_vars = inventory_dir / "host_vars" / f"{self.HOST}.yml"
            host_vars.parent.mkdir(parents=True)
            host_vars.write_text(VAULTED, encoding="utf-8")
            vault.write_text("vault\n", encoding="utf-8")
            inventory_file.write_text(
                f"all: {{children: {{{self.ROLE}: {{hosts: {{{self.HOST}: {{}}}}}}}}}}\n",
                encoding="utf-8",
            )
            scratch = Path(shutil.copy(inventory_file, Path(tmp) / "scratch.yml"))
            before = self._files(inventory_dir, host_vars.parent)

            self._run(inventory_dir, scratch, vault)

            users = load_document(host_vars)["users"]
            self.assertIn("breakglass-admin", users)
            self.assertNotIn("web-app-semaphore-breakglass", users)
            self.assertEqual(
                [self.ROLE], list(load_document(scratch)["all"]["children"])
            )
            after = self._files(inventory_dir, host_vars.parent)
            del before[str(host_vars)], after[str(host_vars)]
            self.assertEqual(before, after)


if __name__ == "__main__":
    unittest.main()
