from __future__ import annotations

import json
import shlex
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from cli.administration.inventory.ruamel_io import dump_document, load_document
from cli.administration.inventory.validate.settings import validate_settings
from utils.cache.files import PROJECT_ROOT

ROLE = "web-app-listmonk"
WITHOUT_SSO = "web-app-confluence"
HOST = "shop"
NO_FORMS = {
    "applications": {
        "sys-preflight": {
            "services": {"preflight": {"checks": {"forms": {"enabled": False}}}}
        }
    }
}


class TestRecoveryCommand(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.inventory = self.folder / "my inventory"
        self.inventory.mkdir()
        self.servers = self.inventory / "servers.yml"
        self.host_vars = self.inventory / "host_vars" / f"{HOST}.yml"
        self.password = self.folder / "password"
        self.password.write_text("x\n", encoding="utf-8")

    def run_command(self, command: str) -> None:
        words = shlex.split(command)
        self.assertEqual(words[0], "infinito")
        done = subprocess.run(
            [sys.executable, "-m", "cli", *words[1:]],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(done.returncode, 0, done.stderr[-2000:])

    def provision(self, role: str) -> None:
        self.run_command(
            f"infinito administration inventory provision {shlex.quote(str(self.inventory))}"
            f" --host {HOST} --include {role}"
            f" --inventory-file {shlex.quote(str(self.servers))}"
            f" --vault-password-file {self.password}"
            f" --vars {shlex.quote(json.dumps(NO_FORMS))}"
        )
        self.assertEqual(self.validate(), [])

    def recover(self, key: str) -> None:
        errors = self.validate()
        self.assertEqual(len(errors), 1, errors)
        self.assertIn(f"lacks the credentials {key};", errors[0])
        scratch = self.folder / "scratch.yml"
        shutil.copy(self.servers, scratch)
        self.run_command(
            errors[0]
            .split("add them with: ", 1)[1]
            .replace(f"<scratch copy of {self.servers}>", str(scratch))
            .replace("<vault password file>", str(self.password))
        )
        self.assertEqual(self.validate(), [])

    def credentials(self) -> dict[str, str]:
        block = load_document(self.host_vars)["applications"][ROLE]
        return {
            key: str(value) for key, value in block["secrets"]["credentials"].items()
        }

    def validate(self) -> list[str]:
        return validate_settings(self.inventory, PROJECT_ROOT / "roles")

    def test_the_printed_command_adds_what_the_validator_misses(self):
        self.provision(ROLE)
        before = self.credentials()
        document = load_document(self.host_vars)
        del document["applications"][ROLE]["secrets"]["credentials"][
            "database_password"
        ]
        dump_document(self.host_vars, document)
        self.recover("database_password")
        after = self.credentials()
        self.assertNotEqual(after.pop("database_password"), before["database_password"])
        del before["database_password"]
        self.assertEqual(after, before)

    def test_the_printed_command_follows_a_service_the_inventory_switches_on(self):
        self.provision(WITHOUT_SSO)
        document = load_document(self.host_vars)
        document["applications"][WITHOUT_SSO]["services"] = {"sso": {"enabled": True}}
        dump_document(self.host_vars, document)
        self.recover("sso_proxy_cookie_secret")


if __name__ == "__main__":
    unittest.main()
