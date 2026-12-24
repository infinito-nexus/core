# covers: ansible.cfg cli/** group_vars/** meta/distros.yml roles/**
from __future__ import annotations

import contextlib
import io
import shlex
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from cli.administration.inventory.provision import cli as provision_cli
from cli.administration.inventory.ruamel_io import dump_document, load_document
from cli.administration.inventory.validate.users import compare_user_keys

SECRET = "s3cret-become"


class VaultStepReachedError(Exception):
    pass


class UnreadableStdin(io.StringIO):
    def readline(self, *args, **kwargs):
        raise AssertionError("stdin was read without --become-password-stdin")


class TerminalStdin(UnreadableStdin):
    def isatty(self):
        return True


class TestReadBecomePassword(unittest.TestCase):
    def test_only_the_line_ending_is_stripped(self):
        for raw, expected in (
            (f"{SECRET}\n", SECRET),
            (f"{SECRET}\r\n", SECRET),
            (f"{SECRET} \n", f"{SECRET} "),
            (f"{SECRET} \r\n", f"{SECRET} "),
            (SECRET, SECRET),
            (f"{SECRET}\nsecond line\n", SECRET),
        ):
            with self.subTest(raw=raw):
                self.assertEqual(
                    provision_cli._read_become_password(io.StringIO(raw)), expected
                )

    def test_an_empty_line_is_fatal(self):
        for raw in ("", "\n", "\r\n"):
            with self.subTest(raw=raw), self.assertRaises(SystemExit):
                provision_cli._read_become_password(io.StringIO(raw))

    def test_a_terminal_is_prompted_without_echo(self):
        with patch.object(
            provision_cli.getpass, "getpass", return_value=SECRET
        ) as prompt:
            self.assertEqual(
                provision_cli._read_become_password(TerminalStdin()), SECRET
            )
        prompt.assert_called_once()


class TestMainBecomePassword(unittest.TestCase):
    def _main(self, argv_tail: list[str], stdin: io.StringIO):
        with tempfile.TemporaryDirectory() as inventory_dir:
            argv = [str(Path(inventory_dir) / "inv"), *argv_tail]
            with (
                patch.object(
                    provision_cli,
                    "generate_dynamic_inventory",
                    return_value={"all": {"children": {}}},
                ),
                patch.object(provision_cli, "named_gateway_host", return_value=""),
                patch.object(provision_cli, "ensure_host_vars_file"),
                patch.object(provision_cli, "reconcile_services_disabled_from_env"),
                patch.object(
                    provision_cli,
                    "ensure_become_password",
                    side_effect=VaultStepReachedError,
                ) as vault,
                patch.object(provision_cli.sys, "stdin", stdin),
                contextlib.redirect_stdout(io.StringIO()),
                self.assertRaises(VaultStepReachedError),
            ):
                provision_cli.main(argv)
        return argv, vault.call_args.kwargs

    def test_the_password_piped_on_stdin_is_vaulted(self):
        argv, kwargs = self._main(
            ["--become-password-stdin"], io.StringIO(f"{SECRET}\n")
        )
        self.assertEqual(kwargs["become_password"], SECRET)
        self.assertNotIn(SECRET, " ".join(argv))

    def test_without_the_flag_stdin_is_not_read(self):
        _argv, kwargs = self._main([], UnreadableStdin())
        self.assertIsNone(kwargs["become_password"])

    def test_a_password_on_argv_is_refused_without_being_printed(self):
        for argv in (
            ["inventories/x", "--become-password", SECRET],
            ["inventories/x", f"--become-password={SECRET}"],
            ["inventories/x", "--become-pass", SECRET],
            [f"--become={SECRET}", "inventories/x"],
            ["--become-pass", SECRET, "inventories/x"],
            ["--become-pass", SECRET],
            ["inventories/x", f"--become-password-stdin={SECRET}"],
        ):
            stdout, stderr = io.StringIO(), io.StringIO()
            with (
                self.subTest(argv=argv),
                patch.object(
                    provision_cli,
                    "detect_project_root",
                    side_effect=VaultStepReachedError,
                ),
                patch.object(provision_cli.sys, "stdin", UnreadableStdin()),
                contextlib.redirect_stdout(stdout),
                contextlib.redirect_stderr(stderr),
                self.assertRaises(SystemExit) as raised,
            ):
                provision_cli.main(argv)
            self.assertNotIn(SECRET, str(raised.exception.code))
            self.assertNotIn(SECRET, stdout.getvalue())
            self.assertNotIn(SECRET, stderr.getvalue())


def _every_application(host: str, **_kwargs) -> dict:
    return {
        "all": {
            "children": {
                app: {"hosts": {host: {}}}
                for app in ("web-app-nextcloud", "web-app-semaphore")
            }
        }
    }


class TestMigrationCommand(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "inv"
        self.inventory_file = self.root / "servers.yml"
        self.host_vars = self.root / "host_vars" / "server1.yml"
        self.vault_password_file = Path(tmp.name).resolve() / "vault-password"
        self.vault_password_file.write_text("vault\n", encoding="utf-8")
        self.groups = {"web-app-semaphore": {"hosts": {"server1": {}}}}
        dump_document(self.inventory_file, {"all": {"children": self.groups}})
        dump_document(
            self.host_vars,
            {"users": {"web-app-semaphore-breakglass": {"password": "pinned"}}},
        )

    def _run_the_printed_command(self) -> None:
        users = load_document(self.host_vars)["users"]
        (message,) = compare_user_keys(users, {}, str(self.host_vars))
        command = message.split("`")[1]
        for placeholder, value in (
            ("<inventory_dir>", self.root),
            ("<scratch copy of the inventory file>", self.inventory_file),
            ("<host>", "server1"),
            ("<roles of the host>", "web-app-semaphore"),
            ("<vault_password_file>", self.vault_password_file),
        ):
            command = command.replace(placeholder, str(value))
        argv = shlex.split(command.partition(" provision ")[2])
        with (
            patch.object(
                provision_cli,
                "generate_dynamic_inventory",
                side_effect=_every_application,
            ),
            patch.object(provision_cli, "generate_user_passwords", return_value=0),
            patch.object(provision_cli, "generate_credentials_for_roles"),
            patch.object(provision_cli, "ensure_become_password"),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            provision_cli.main(argv)

    def test_the_command_the_validator_prints_moves_only_the_old_key(self):
        self._run_the_printed_command()
        self.assertEqual(
            {"breakglass-admin": {"password": "pinned"}},
            load_document(self.host_vars)["users"],
        )
        self.assertEqual(
            self.groups, load_document(self.inventory_file)["all"]["children"]
        )
        self.assertEqual(
            {self.inventory_file, self.host_vars.parent}, set(self.root.iterdir())
        )
        self.assertEqual([self.host_vars], list(self.host_vars.parent.iterdir()))


if __name__ == "__main__":
    unittest.main()
