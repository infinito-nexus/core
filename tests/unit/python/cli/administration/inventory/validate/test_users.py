# covers: ansible.cfg meta/distros.yml
"""Unit tests for ``cli.administration.inventory.validate.users``."""

from __future__ import annotations

import io
import unittest
from contextlib import redirect_stderr

from cli.administration.inventory.validate.users import compare_user_keys


class TestCompareUserKeys(unittest.TestCase):
    def test_all_keys_match_returns_empty(self):
        users = {"alice": {"email": "a@example.org"}}
        defaults = {"alice": {"email": "default"}}
        self.assertEqual(compare_user_keys(users, defaults, "src"), [])

    def test_unknown_user_warns_to_stderr(self):
        users = {"bob": {"email": "b@example.org"}}
        defaults = {"alice": {"email": "default"}}
        buf = io.StringIO()
        with redirect_stderr(buf):
            result = compare_user_keys(users, defaults, "src")
        self.assertEqual(result, [])
        self.assertIn("Unknown user 'bob'", buf.getvalue())

    def test_an_inventory_only_user_with_its_own_username_does_not_warn(self):
        users = {"biber": {"username": "biber", "email": "b@example.org"}}
        defaults = {"alice": {"email": "default"}}
        buf = io.StringIO()
        with redirect_stderr(buf):
            result = compare_user_keys(users, defaults, "src")
        self.assertEqual(result, [])
        self.assertEqual(buf.getvalue(), "")

    def test_missing_default_for_extra_key(self):
        users = {"alice": {"email": "a@example.org", "extra": True}}
        defaults = {"alice": {"email": "default"}}
        result = compare_user_keys(users, defaults, "src")
        self.assertEqual(len(result), 1)
        self.assertIn("Missing default for user 'alice'", result[0])
        self.assertIn("'extra'", result[0])

    def test_a_renamed_user_key_is_an_error_that_names_the_migration(self):
        users = {"web-app-semaphore-breakglass": {"password": "secret"}}
        buf = io.StringIO()
        with redirect_stderr(buf):
            result = compare_user_keys(users, {"alice": {}}, "inv/host_vars/server.yml")
        self.assertEqual(len(result), 1)
        self.assertIn("breakglass-admin", result[0])
        self.assertIn("inventory provision", result[0])
        self.assertNotIn("secret", result[0])

    def test_a_file_the_migration_does_not_read_gets_no_command(self):
        users = {"web-app-semaphore-breakglass": {"password": "secret"}}
        for source in (
            "inv/group_vars/all.yml",
            "inv/host_vars/server/users.yml",
            "inv/devices.yml",
        ):
            with self.subTest(source=source):
                (error,) = compare_user_keys(users, {}, source)
                self.assertIn("'breakglass-admin'", error)
                self.assertIn("by hand", error)
                self.assertNotIn("inventory provision", error)

    def test_an_unrelated_unknown_key_stays_a_warning(self):
        buf = io.StringIO()
        with redirect_stderr(buf):
            result = compare_user_keys({"web-app-x-old": {}}, {"alice": {}}, "src")
        self.assertEqual(result, [])

    def test_password_key_is_skipped(self):
        users = {"alice": {"password": "secret", "email": "a@example.org"}}
        defaults = {"alice": {"email": "default"}}
        self.assertEqual(compare_user_keys(users, defaults, "src"), [])

    def test_credentials_key_is_skipped(self):
        users = {"alice": {"credentials": {"api": "k"}, "email": "a@example.org"}}
        defaults = {"alice": {"email": "default"}}
        self.assertEqual(compare_user_keys(users, defaults, "src"), [])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
