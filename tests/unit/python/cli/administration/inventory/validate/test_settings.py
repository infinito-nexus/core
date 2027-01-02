# covers: ansible.cfg group_vars/** plugins/filter/** plugins/lookup/** roles/*/meta/** roles/*/vars/main.yml roles/sys-preflight/lookup_plugins/** utils/**
from __future__ import annotations

import contextlib
import io
import sys
import unittest
import unittest.mock
from pathlib import Path
from tempfile import TemporaryDirectory

from cli.administration.inventory.credentials.schema import (
    DEFAULT,
    PLAIN,
    SchemaInventoryManager,
    credential_schema,
)
from cli.administration.inventory.validate.settings import (
    missing_credentials,
    validate_settings,
)
from utils.annotations.message import mask
from utils.cache.yaml import dump_yaml_str
from utils.roles.mapping import (
    ROLE_FILE_META_SECRETS,
    ROLE_FILE_META_SERVICES,
    ROLE_FILE_VARS_MAIN,
)

from . import PROJECT_ROOT

ROLES_DIR = PROJECT_ROOT / "roles"
FORMS_ROLE = "web-app-listmonk"
VAULTED = "!vault |\n            $ANSIBLE_VAULT;1.1;AES256\n            61626364"
UNREADABLE = "\"{{ lookup('file', 'no-such-key') }}\""
SCHEMA = {
    "credentials": {
        "made": {"algorithm": "alphanumeric", "length": 32},
        "nested": {"key": {"algorithm": "sha256"}},
        "typed": {"algorithm": "plain"},
        "described": {"description": "supplied by a person"},
        "derived": {"algorithm": "sha256", "default": "{{ other }}"},
    }
}
SERVICES = {
    name: {"enabled": True}
    for name in (
        "mariadb",
        "sso",
        "seaweedfs",
        "rabbitmq",
        "elasticsearch",
        "typesense",
    )
}


class TestMissingCredentials(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.roles = Path(tmp.name)
        self.write(ROLE_FILE_META_SECRETS, SCHEMA)
        self.write(ROLE_FILE_VARS_MAIN, {"application_id": "web-app-a"})

    def write(self, name: str, content: dict) -> None:
        path = self.roles / "web-app-a" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(dump_yaml_str(content), encoding="utf-8")

    def judge(
        self, credentials: dict, services: dict | None = None
    ) -> dict[str, list[str]]:
        block = {"secrets": {"credentials": credentials}, "services": services or {}}
        return missing_credentials(
            {"web-app-a": block}, ["web-app-a", "all"], self.roles
        )

    def test_only_what_the_provisioning_generates_is_missed(self):
        self.assertEqual(self.judge({}), {"web-app-a": ["made", "nested.key"]})

    def test_a_held_credential_and_a_reference_pass(self):
        held = {"made": {"openbao": "a/b#value"}, "nested": {"key": "x"}}
        self.assertEqual(self.judge(held), {})

    def test_a_role_the_inventory_does_not_mention_is_named(self):
        self.assertEqual(
            list(missing_credentials({}, ["web-app-a"], self.roles)), ["web-app-a"]
        )

    def test_every_credential_a_service_makes_the_provisioning_write_is_missed(self):
        self.write(ROLE_FILE_META_SECRETS, {})
        self.write(ROLE_FILE_META_SERVICES, SERVICES)
        written = SchemaInventoryManager(self.roles / "web-app-a").apply_schema()
        credentials = written["applications"]["web-app-a"]["secrets"]["credentials"]
        self.assertEqual(len(credentials), len(SERVICES))
        self.assertEqual(self.judge(credentials), {})
        for key in credentials:
            with self.subTest(key=key):
                held = {name: "x" for name in credentials if name != key}
                self.assertEqual(self.judge(held), {"web-app-a": [key]})

    def test_a_service_the_inventory_switches_off_needs_no_credential(self):
        self.write(ROLE_FILE_META_SECRETS, {})
        self.write(ROLE_FILE_META_SERVICES, SERVICES)
        switched_off = {name: {"enabled": False} for name in SERVICES}
        self.assertEqual(self.judge({}, switched_off), {})

    def test_a_credential_of_the_schema_and_of_a_service_is_named_once(self):
        self.write(
            ROLE_FILE_META_SECRETS,
            {"credentials": {"database_password": {"algorithm": "alphanumeric"}}},
        )
        self.write(ROLE_FILE_META_SERVICES, {"mariadb": {"enabled": True}})
        self.assertEqual(self.judge({}), {"web-app-a": ["database_password"]})


class TestValidateSettings(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "host_vars").mkdir()
        (self.root / "servers.yml").write_text(
            f"all:\n  children:\n    {FORMS_ROLE}:\n      hosts:\n        shop:\n",
            encoding="utf-8",
        )

    def report(self, lang: str, others: str = "", **scope) -> tuple[list[str], str]:
        (self.root / "host_vars" / "shop.yml").write_text(
            f"{others}"
            "applications:\n"
            "  sys-preflight:\n"
            "    services:\n"
            "      preflight:\n"
            "        checks:\n"
            "          forms:\n"
            f"            enabled: {scope.pop('forms', 'true')}\n"
            f"  {FORMS_ROLE}:\n"
            "    services:\n"
            "      listmonk:\n"
            "        settings:\n"
            f"          lang: {lang}\n"
            "    secrets:\n"
            "      credentials:\n"
            f"        administrator_password: {VAULTED}\n",
            encoding="utf-8",
        )
        warnings = io.StringIO()
        with contextlib.redirect_stderr(warnings):
            errors = validate_settings(self.root, ROLES_DIR, **scope)
        return errors, warnings.getvalue()

    def judge(self, lang: str, **scope) -> list[str]:
        errors, warnings = self.report(lang, **scope)
        self.assertEqual(warnings, "")
        return errors

    def assert_names_every_credential(self, error: str) -> None:
        generated = {
            entry["key"]
            for entry in credential_schema(ROLES_DIR, [FORMS_ROLE])["credentials"]
            if entry["application"] == FORMS_ROLE
            and entry["algorithm"] not in {DEFAULT, PLAIN}
        }
        self.assertTrue(generated)
        opening = f"shop: {FORMS_ROLE} lacks the credentials "
        self.assertTrue(error.startswith(opening), error)
        named = error.removeprefix(opening).split(";")[0].split(", ")
        self.assertEqual(sorted(named), sorted(generated))

    def test_a_value_that_does_not_work_out_is_named_without_its_text(self):
        errors = [error for error in self.judge(UNREADABLE) if "template text" in error]
        self.assertTrue(errors)
        self.assertTrue(errors[0].startswith(f"shop: {FORMS_ROLE} "), errors[0])
        self.assertNotIn("no-such-key", " ".join(errors))

    def test_values_that_work_out_leave_only_the_credentials(self):
        (error,) = self.judge("en")
        self.assert_names_every_credential(error)

    def test_the_recovery_command_names_the_inventory_the_host_and_the_role(self):
        (error,) = self.judge("en")
        self.assertIn(
            f"infinito administration inventory provision {self.root} --host shop "
            f"--include {FORMS_ROLE} "
            f"--inventory-file <scratch copy of {self.root / 'servers.yml'}> "
            "--vault-password-file <vault password file>",
            error,
        )

    def test_a_host_without_the_forms_check_still_names_its_credentials(self):
        for switch in ("false", '"no"', UNREADABLE):
            with self.subTest(switch=switch):
                (error,) = self.judge(UNREADABLE, forms=switch)
                self.assert_names_every_credential(error)

    def test_forms_that_cannot_be_read_leave_the_credentials(self):
        errors, warnings = self.report("en", f"DOMAIN_PRIMARY: {UNREADABLE}\n")
        (error,) = errors
        self.assert_names_every_credential(error)
        self.assertIn("Warning: shop: ", warnings)
        self.assertNotIn("no-such-key", warnings)

    def test_a_deploy_of_another_application_skips_the_credentials(self):
        self.assertEqual(self.judge("en", applications=["web-app-other"]), [])

    def test_the_passwords_it_discards_are_not_registered_as_secrets(self):
        commands = io.StringIO()
        with (
            unittest.mock.patch.object(sys, "__stderr__", commands),
            unittest.mock.patch.dict("os.environ", {"GITHUB_ACTIONS": "true"}),
        ):
            self.judge("en")
            self.assertEqual(commands.getvalue().count("::add-mask::"), 0)
            mask("kept")
        self.assertEqual(commands.getvalue().count("::add-mask::"), 1)


if __name__ == "__main__":
    unittest.main()
