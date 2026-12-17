from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

_SPEC = importlib.util.spec_from_file_location(
    "hermes_vault_fakes", Path(__file__).with_name("_vault_fakes.py")
)
FAKES = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(FAKES)
STORE = FAKES.STORE
MASTER = FAKES.MASTER


class TestBootstrap(FAKES.VaultCase, unittest.TestCase):
    def test_a_complete_bootstrap_opens_the_vault(self) -> None:
        self.assertEqual("created", self.vault().init())

    def test_a_missing_value_refuses_to_start_and_names_only_the_key(self) -> None:
        for app_password, master, missing in (
            ("", MASTER, "vault_nextcloud_app_password"),
            (FAKES.APP_PASSWORD, "", "vault_master_password"),
        ):
            with self.subTest(missing=missing):
                self.write_bootstrap(app_password, master)
                with self.assertRaises(STORE.VaultError) as raised:
                    self.vault()
                self.assertIn(missing, str(raised.exception))
                self.assertNotIn(MASTER, str(raised.exception))
                self.assertNotIn(FAKES.APP_PASSWORD, str(raised.exception))

    def test_a_missing_bootstrap_file_refuses_to_start(self) -> None:
        self.bootstrap.unlink()
        with self.assertRaises(STORE.VaultError):
            self.vault()

    def test_unset_settings_are_refused(self) -> None:
        with self.assertRaises(STORE.VaultError):
            STORE.Settings({**self.env(), "HERMES_VAULT_URL": ""})
        with self.assertRaises(STORE.VaultError):
            STORE.Settings({**self.env(), "HERMES_VAULT_EXPORTS": "[1]"})


class TestInit(FAKES.VaultCase, unittest.TestCase):
    def test_init_creates_a_missing_database(self) -> None:
        self.assertEqual("created", self.vault().init())
        self.assertEqual({}, self.stored())

    def test_init_leaves_an_existing_database_untouched(self) -> None:
        self.vault().init()
        self.vault().add("Mail/agent", username="agent")
        before = self.store.body
        self.assertEqual("exists", self.vault().init())
        self.assertEqual(before, self.store.body)


class TestEntries(FAKES.VaultCase, unittest.TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.vault().init()

    def test_add_list_and_show_hide_the_password(self) -> None:
        vault = self.vault()
        vault.add("Mail/agent", username="agent", url="https://mail.example")
        self.assertEqual(["Mail/agent"], vault.list())
        self.assertEqual(
            {"Title": "agent", "UserName": "agent", "URL": "https://mail.example"},
            vault.show("Mail/agent"),
        )
        self.assertTrue(self.stored()["Mail/agent"]["Password"])

    def test_an_entry_name_starting_with_a_dash_is_stored_under_that_name(
        self,
    ) -> None:
        vault = self.vault()
        vault.add("-rogue", username="agent")
        self.assertEqual("agent", self.stored()["-rogue"]["UserName"])

    def test_edit_with_generate_replaces_the_password(self) -> None:
        vault = self.vault()
        vault.add("Mail/agent")
        before = self.stored()["Mail/agent"]["Password"]
        vault.edit("Mail/agent", generate=True)
        self.assertNotEqual(before, self.stored()["Mail/agent"]["Password"])

    def test_edit_without_generate_keeps_the_password(self) -> None:
        vault = self.vault()
        vault.add("Mail/agent")
        before = self.stored()["Mail/agent"]["Password"]
        vault.edit("Mail/agent", username="renamed")
        self.assertEqual(before, self.stored()["Mail/agent"]["Password"])
        self.assertEqual("renamed", self.stored()["Mail/agent"]["UserName"])

    def test_delete_without_confirmation_is_refused_and_keeps_the_entry(self) -> None:
        vault = self.vault()
        vault.add("Mail/agent")
        self.assertEqual("confirmation required", vault.delete("Mail/agent"))
        self.assertIn("Mail/agent", self.stored())

    def test_delete_with_confirmation_removes_the_entry(self) -> None:
        vault = self.vault()
        vault.add("Mail/agent")
        self.assertEqual("deleted", vault.delete("Mail/agent", confirmed=True))
        self.assertNotIn("Mail/agent", self.stored())

    def test_every_write_is_logged_without_values(self) -> None:
        vault = self.vault()
        vault.add("Mail/agent")
        vault.delete("Mail/agent")
        password = self.stored()["Mail/agent"]["Password"]
        self.assertEqual(
            [
                ("init", "created"),
                ("add", "stored"),
                ("delete", "confirmation required"),
            ],
            [(line["action"], line["outcome"]) for line in self.log_lines()],
        )
        self.assertNotIn(password, json.dumps(self.log_lines()))

    def test_exports_name_each_configured_password(self) -> None:
        self.vault().add("Matrix")
        password = self.stored()["Matrix"]["Password"]
        self.assertEqual(
            [f"MATRIX_ACCESS_TOKEN={password}"],
            self.vault({"MATRIX_ACCESS_TOKEN": "Matrix"}).exports(),
        )
        self.assertEqual([], self.vault().exports())


class TestImportEnv(FAKES.VaultCase, unittest.TestCase):
    TOKEN = "token-placeholder-value"

    def setUp(self) -> None:
        super().setUp()
        self.vault().init()
        self.argvs: list = []

        def recording(argv: list, stdin: str) -> tuple[int, str, str]:
            self.argvs.append(argv)
            return FAKES.fake_keepass(argv, stdin)

        self.importer = self.vault(importable=["GITHUB_TOKEN"], runner=recording)

    def test_an_allowlisted_variable_creates_a_missing_entry(self) -> None:
        self.importer.import_env(
            "GitHub/token", "GITHUB_TOKEN", {"GITHUB_TOKEN": self.TOKEN}
        )
        self.assertEqual(self.TOKEN, self.stored()["GitHub/token"]["Password"])

    def test_an_allowlisted_variable_replaces_an_existing_password(self) -> None:
        self.importer.add("GitHub/token", username="agent")
        self.importer.import_env(
            "GitHub/token", "GITHUB_TOKEN", {"GITHUB_TOKEN": self.TOKEN}
        )
        self.assertEqual(self.TOKEN, self.stored()["GitHub/token"]["Password"])
        self.assertEqual("agent", self.stored()["GitHub/token"]["UserName"])

    def test_a_name_off_the_allowlist_is_refused_and_stores_nothing(self) -> None:
        with self.assertRaises(STORE.VaultError) as raised:
            self.importer.import_env("Aws", "AWS_SECRET", {"AWS_SECRET": self.TOKEN})
        self.assertIn("AWS_SECRET", str(raised.exception))
        self.assertNotIn(self.TOKEN, str(raised.exception))
        self.assertNotIn("Aws", self.stored())

    def test_an_empty_allowlist_refuses_every_name(self) -> None:
        with self.assertRaises(STORE.VaultError):
            self.vault().import_env(
                "GitHub/token", "GITHUB_TOKEN", {"GITHUB_TOKEN": self.TOKEN}
            )

    def test_an_unset_or_empty_variable_is_refused(self) -> None:
        for env in ({}, {"GITHUB_TOKEN": ""}):
            with self.subTest(env=env):
                with self.assertRaises(STORE.VaultError) as raised:
                    self.importer.import_env("GitHub/token", "GITHUB_TOKEN", env)
                self.assertIn("unset or empty", str(raised.exception))
        self.assertNotIn("GitHub/token", self.stored())

    def test_a_multi_line_value_is_refused(self) -> None:
        with self.assertRaises(STORE.VaultError):
            self.importer.import_env(
                "GitHub/token", "GITHUB_TOKEN", {"GITHUB_TOKEN": "a\nb"}
            )

    def test_the_value_never_reaches_argv_or_the_audit_log(self) -> None:
        self.importer.import_env(
            "GitHub/token", "GITHUB_TOKEN", {"GITHUB_TOKEN": self.TOKEN}
        )
        self.assertTrue(self.argvs)
        self.assertNotIn(self.TOKEN, json.dumps(self.argvs))
        self.assertIn("-p", [word for argv in self.argvs for word in argv])
        self.assertNotIn(self.TOKEN, json.dumps(self.log_lines()))
        self.assertEqual("import-env", self.log_lines()[-1]["action"])

    def test_a_malformed_allowlist_is_refused(self) -> None:
        for raw in ("GITHUB_TOKEN", "{}", "[1]"):
            with self.subTest(raw=raw), self.assertRaises(STORE.VaultError):
                STORE.Settings({**self.env(), "HERMES_VAULT_IMPORTABLE_ENV": raw})


@unittest.skipUnless(shutil.which("keepassxc-cli"), "keepassxc-cli is not installed")
class TestRealKeePass(unittest.TestCase):
    def run_cli(self, argv: list, stdin: str) -> tuple[int, str, str]:
        result = subprocess.run(
            argv, input=stdin, capture_output=True, text=True, check=False
        )
        return result.returncode, result.stdout, result.stderr

    def test_create_add_and_merge_with_keepassxc_cli(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            keepass = STORE.KeePass(MASTER, self.run_cli)
            ours, theirs = Path(tmp, "ours.kdbx"), Path(tmp, "theirs.kdbx")
            keepass.run("db-create", "-p", str(ours), repeat=True)
            shutil.copy(ours, theirs)
            keepass.run("add", "-q", "-g", "-L", "20", str(ours), "Ours")
            keepass.run("add", "-q", "-g", "-L", "20", str(theirs), "Theirs")
            keepass.run("merge", "-q", "-s", str(theirs), str(ours))
            self.assertEqual(
                {"Ours", "Theirs"},
                set(keepass.run("ls", "-q", "-R", "-f", str(theirs)).split()),
            )


@unittest.skipUnless(shutil.which("keepassxc-cli"), "keepassxc-cli is not installed")
class TestRealKeePassVault(FAKES.VaultCase, unittest.TestCase):
    def run_cli(self, argv: list, stdin: str) -> tuple[int, str, str]:
        result = subprocess.run(
            argv, input=stdin, capture_output=True, text=True, check=False
        )
        return result.returncode, result.stdout, result.stderr

    def test_keepassxc_cli_takes_a_dash_entry_name_as_the_entry(self) -> None:
        vault = STORE.Vault(STORE.Settings(self.env()), self.run_cli)
        vault.init()
        vault.add("-rogue", username="agent")
        self.assertEqual(["-rogue"], vault.list())
        self.assertEqual("agent", vault.show("-rogue")["UserName"])


if __name__ == "__main__":
    unittest.main()
