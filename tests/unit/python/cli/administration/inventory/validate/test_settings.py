# covers: ansible.cfg group_vars/** plugins/filter/** plugins/lookup/** roles/*/meta/** roles/sys-preflight/lookup_plugins/** utils/**
from __future__ import annotations

import contextlib
import io
import sys
import unittest
import unittest.mock
from pathlib import Path
from tempfile import TemporaryDirectory

from cli.administration.inventory.validate.settings import (
    missing_credentials,
    validate_settings,
)
from utils.annotations.message import mask
from utils.cache.reset import _reset_cache_for_tests
from utils.cache.yaml import dump_yaml_str
from utils.roles.mapping import ROLE_FILE_META_SECRETS, ROLE_FILE_META_SERVICES

from . import PROJECT_ROOT

ROLES_DIR = PROJECT_ROOT / "roles"
FORMS_ROLE = "web-app-listmonk"
VAULTED = "!vault |\n            $ANSIBLE_VAULT;1.1;AES256\n            61626364"
UNKNOWN = "{{ lookup('no_such_lookup') }}"
SCHEMA = {
    "credentials": {
        "made": {"algorithm": "alphanumeric", "length": 32},
        "nested": {"key": {"algorithm": "sha256"}},
        "typed": {"algorithm": "plain"},
        "described": {"description": "supplied by a person"},
        "derived": {"algorithm": "sha256", "default": "{{ other }}"},
    }
}


class TestMissingCredentials(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.roles = Path(tmp.name)
        path = self.roles / "web-app-a" / ROLE_FILE_META_SECRETS
        path.parent.mkdir(parents=True)
        path.write_text(dump_yaml_str(SCHEMA), encoding="utf-8")

    def judge(self, credentials: dict) -> list[str]:
        applications = {"web-app-a": {"secrets": {"credentials": credentials}}}
        return missing_credentials(
            applications, ["web-app-a", "all"], self.roles, "provision"
        )

    def test_only_what_the_provisioning_generates_is_missed(self):
        (message,) = self.judge({})
        self.assertIn("web-app-a lacks the credentials made, nested.key;", message)
        self.assertTrue(message.endswith("provision --include web-app-a"), message)

    def test_a_credential_an_enabled_service_needs_is_missed(self):
        path = self.roles / "web-app-a" / ROLE_FILE_META_SERVICES
        path.write_text(
            dump_yaml_str({"typesense": {"enabled": True}, "sso": {"enabled": False}}),
            encoding="utf-8",
        )
        (message,) = self.judge({"made": "x", "nested": {"key": "x"}})
        self.assertIn("lacks the credentials typesense_password;", message)

    def test_a_held_credential_and_a_reference_pass(self):
        held = {"made": {"openbao": "a/b#value"}, "nested": {"key": "x"}}
        self.assertEqual(self.judge(held), [])

    def test_a_role_the_inventory_does_not_mention_is_named(self):
        found = missing_credentials({}, ["web-app-a"], self.roles, "provision")
        self.assertEqual(len(found), 1)


class TestValidateSettings(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.switch = "true"
        self.warned = ""
        (self.root / "host_vars").mkdir()
        (self.root / "servers.yml").write_text(
            f"all:\n  children:\n    {FORMS_ROLE}:\n      hosts:\n        shop:\n",
            encoding="utf-8",
        )

    def judge(self, lang: str, **scope) -> list[str]:
        (self.root / "host_vars" / "shop.yml").write_text(
            "applications:\n"
            f"  {FORMS_ROLE}:\n"
            "    services:\n"
            "      listmonk:\n"
            "        settings:\n"
            f"          lang: {lang}\n"
            "    secrets:\n"
            "      credentials:\n"
            f"        administrator_password: {VAULTED}\n"
            "  sys-preflight:\n"
            "    services:\n"
            "      preflight:\n"
            "        checks:\n"
            "          forms:\n"
            f"            enabled: {self.switch}\n",
            encoding="utf-8",
        )
        _reset_cache_for_tests()
        warnings = io.StringIO()
        with contextlib.redirect_stderr(warnings):
            errors = validate_settings(self.root, ROLES_DIR, **scope)
        self.assertEqual(
            bool(self.warned), bool(warnings.getvalue()), warnings.getvalue()
        )
        self.assertIn(self.warned, warnings.getvalue())
        return errors

    def test_a_value_that_does_not_work_out_is_named_without_its_text(self):
        errors = [
            error
            for error in self.judge("\"{{ lookup('file', 'no-such-key') }}\"")
            if "template text" in error
        ]
        self.assertTrue(errors)
        self.assertTrue(errors[0].startswith(f"shop: {FORMS_ROLE} "), errors[0])
        self.assertNotIn("no-such-key", " ".join(errors))

    def test_values_that_work_out_leave_only_the_credentials(self):
        (error,) = self.judge("en")
        self.assertIn(f"shop: {FORMS_ROLE} lacks the credentials ", error)
        self.assertIn("database_password", error)
        self.assertNotIn("administrator_password", error)
        self.assertIn(
            f" provision {self.root} --host shop "
            f"--inventory-file {self.root / 'servers.yml'} --include {FORMS_ROLE}",
            error,
        )

    def test_the_switch_of_the_pre_flight_leaves_only_the_credentials(self):
        self.switch = "false"
        (error,) = self.judge("\"{{ lookup('file', 'no-such-key') }}\"")
        self.assertIn("lacks the credentials", error)

    def test_a_form_check_that_fails_keeps_the_missing_credentials(self):
        self.warned = "could not be checked"
        with unittest.mock.patch(f"{validate_settings.__module__}.FAULTS", UNKNOWN):
            (error,) = self.judge("en")
        self.assertIn("lacks the credentials", error)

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
