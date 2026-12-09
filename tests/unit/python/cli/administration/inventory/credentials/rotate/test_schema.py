from __future__ import annotations

import unittest

from cli.administration.inventory.credentials.rotate.schema import load_role
from utils.roles.mapping import ROLE_FILE_META_SECRETS, ROLE_FILE_TASKS_ROTATE

from ._fixture import APP, FixtureProject


class TestLoadRole(unittest.TestCase):
    def setUp(self):
        self.project = FixtureProject()
        self.addCleanup(self.project.cleanup)
        self.role = load_role(self.project.root / "roles", "web-app-fixture")

    def test_generated_credentials_rotate(self):
        for name in ("api_secret", "webhook_secret"):
            with self.subTest(name=name):
                self.assertEqual(self.role.credential(name).refusal, "")

    def test_credentials_the_command_must_not_touch_are_refused(self):
        for name in (
            "seal_key",
            "admin_token",
            "external_key",
            "webhook_secret_old",
            "push.private",
        ):
            with self.subTest(name=name):
                self.assertNotEqual(self.role.credential(name).refusal, "")

    def test_the_previous_slot_follows_the_name_unless_declared(self):
        self.assertEqual(
            self.role.credential("api_secret").previous, "api_secret_previous"
        )
        self.assertEqual(
            self.role.credential("webhook_secret").previous, "webhook_secret_old"
        )

    def test_a_declared_grace_window_wins(self):
        self.assertLess(
            self.role.credential("webhook_secret").grace_days,
            self.role.credential("api_secret").grace_days,
        )

    def test_an_unknown_name_stops(self):
        with self.assertRaises(SystemExit):
            self.role.credential("missing")

    def test_no_hook_without_the_task_file(self):
        self.assertIsNone(self.role.hook)


class TestHook(unittest.TestCase):
    def test_the_task_file_is_the_hook(self):
        project = FixtureProject(hook=True)
        self.addCleanup(project.cleanup)
        role = load_role(project.root / "roles", "web-app-fixture")
        self.assertEqual(role.hook, role.directory / ROLE_FILE_TASKS_ROTATE)


CONFLICTING_SCHEMA = """\
credentials:
  first:
    algorithm: random_hex_32
    rotation:
      previous: shared_old
  second:
    algorithm: random_hex_32
    rotation:
      previous: shared_old
  negative:
    algorithm: random_hex_32
    rotation:
      grace_days: -1
  ancestor:
    algorithm: random_hex_32
    rotation:
      previous: signing
  signing:
    key:
      algorithm: random_hex_32
  descendant:
    algorithm: random_hex_32
    rotation:
      previous: plain_key.old
  plain_key:
    algorithm: random_hex_32
  clobbering:
    algorithm: random_hex_32
    rotation:
      previous: plain_key
  sibling:
    algorithm: random_hex_32
    rotation:
      previous: signing_old
"""


class TestSchemaConflicts(unittest.TestCase):
    def setUp(self):
        project = FixtureProject()
        self.addCleanup(project.cleanup)
        (project.root / "roles" / APP / ROLE_FILE_META_SECRETS).write_text(
            CONFLICTING_SCHEMA, encoding="utf-8"
        )
        self.role = load_role(project.root / "roles", APP)

    def test_a_shared_previous_slot_refuses_both_credentials(self):
        for name in ("first", "second"):
            with self.subTest(name=name):
                self.assertNotEqual(self.role.credential(name).refusal, "")

    def test_a_negative_grace_window_is_refused(self):
        self.assertNotEqual(self.role.credential("negative").refusal, "")

    def test_a_previous_slot_overlapping_another_credential_is_refused(self):
        for name in ("ancestor", "descendant", "clobbering"):
            with self.subTest(name=name):
                self.assertNotEqual(self.role.credential(name).refusal, "")

    def test_a_distinct_sibling_slot_is_accepted(self):
        self.assertEqual(self.role.credential("sibling").refusal, "")


class TestFileMountedSecrets(unittest.TestCase):
    def _role(self, *, hook: bool, file_secret: bool):
        project = FixtureProject(hook=hook, file_secret=file_secret)
        self.addCleanup(project.cleanup)
        return load_role(project.root / "roles", "web-app-fixture")

    def test_only_secret_entries_count_as_file_secrets(self):
        self.assertEqual(
            self._role(hook=False, file_secret=True).file_secrets, ["api_secret_file"]
        )

    def test_swarm_blocks_a_file_secret_without_a_hook(self):
        role = self._role(hook=False, file_secret=True)
        self.assertNotEqual(role.unverifiable(swarm=True), "")

    def test_compose_has_a_generic_check_for_file_secrets(self):
        role = self._role(hook=False, file_secret=True)
        self.assertEqual(role.unverifiable(swarm=False), "")

    def test_a_hook_lifts_the_swarm_block(self):
        role = self._role(hook=True, file_secret=True)
        self.assertEqual(role.unverifiable(swarm=True), "")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
