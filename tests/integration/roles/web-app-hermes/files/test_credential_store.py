from __future__ import annotations

import importlib
import shutil
import tempfile
import unittest
from pathlib import Path

FAKES = importlib.import_module(
    "tests.unit.python.roles.web-app-hermes.files._vault_fakes"
)
STORE = FAKES.STORE
MASTER = FAKES.MASTER


@unittest.skipUnless(shutil.which("keepassxc-cli"), "keepassxc-cli is not installed")
class TestRealKeePass(unittest.TestCase):
    def test_create_add_and_merge_with_keepassxc_cli(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            keepass = STORE.KeePass(MASTER, STORE.subprocess_runner)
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
    def test_keepassxc_cli_takes_a_dash_entry_name_as_the_entry(self) -> None:
        vault = STORE.Vault(STORE.Settings(self.env()), STORE.subprocess_runner)
        vault.init()
        vault.add("-rogue", username="agent")
        self.assertEqual(["-rogue"], vault.list())
        self.assertEqual("agent", vault.show("-rogue")["UserName"])


if __name__ == "__main__":
    unittest.main()
