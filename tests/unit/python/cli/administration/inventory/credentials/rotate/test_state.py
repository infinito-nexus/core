from __future__ import annotations

import dataclasses
import unittest
from datetime import UTC, datetime, timedelta

from cli.administration.inventory.credentials.rotate import state
from cli.administration.inventory.credentials.rotate.schema import load_role
from cli.administration.inventory.credentials.vault import is_ruamel_vault
from utils.manager.value_generator import ValueGenerator

from ._fixture import APP, OLD_VALUES, FixtureProject

NOW = datetime(2026, 12, 7, 9, 0, tzinfo=UTC)


class _Base:
    def setUp(self):
        self.project = FixtureProject()
        self.addCleanup(self.project.cleanup)
        self.role = load_role(self.project.root / "roles", APP)
        self.document = self.project.document()

    def credentials(self) -> dict:
        return self.document["applications"][APP]["secrets"]["credentials"]

    def start(self, name: str, *, emergency: bool = False, now: datetime = NOW):
        state.start(
            self.document,
            APP,
            self.role.credential(name),
            vault_handler=self.project.vault,
            generator=ValueGenerator(),
            now=now,
            backup="localhost.yml.backup",
            emergency=emergency,
        )

    def complete(self, name: str, *, now: datetime, emergency: bool = False):
        credential = self.role.credential(name)
        state.complete(
            self.document,
            APP,
            credential,
            previous_declared=credential.previous in self.role.credentials,
            now=now,
            backup="localhost.yml.backup",
            emergency=emergency,
        )


class TestStart(_Base, unittest.TestCase):
    def test_the_new_value_replaces_the_old_one(self):
        self.start("api_secret")
        self.assertNotEqual(
            self.project.plaintext("api_secret", self.document),
            OLD_VALUES["api_secret"],
        )

    def test_the_old_value_moves_to_the_previous_slot(self):
        self.start("webhook_secret")
        self.assertEqual(
            self.project.plaintext("webhook_secret_old", self.document),
            OLD_VALUES["webhook_secret"],
        )

    def test_the_grace_window_follows_the_schema(self):
        self.start("webhook_secret")
        record = state.read_stamp(self.document, APP, "webhook_secret")
        self.assertEqual(
            datetime.fromisoformat(record["grace_until"]) - NOW, timedelta(days=3)
        )

    def test_a_plain_old_value_is_kept_vault_encrypted(self):
        self.credentials()["api_secret"] = OLD_VALUES["api_secret"]
        self.start("api_secret")
        self.assertTrue(is_ruamel_vault(self.credentials()["api_secret_previous"]))
        self.assertEqual(
            self.project.plaintext("api_secret_previous", self.document),
            OLD_VALUES["api_secret"],
        )

    def test_an_emergency_keeps_no_old_value(self):
        self.start("webhook_secret", emergency=True)
        self.assertEqual(self.credentials()["webhook_secret_old"], "")

    def test_an_open_rotation_blocks_a_second_start(self):
        self.start("api_secret")
        with self.assertRaises(state.RotationError):
            self.start("api_secret")

    def test_a_refused_credential_is_not_touched(self):
        with self.assertRaises(state.RotationError):
            self.start("seal_key")
        self.assertNotIn("seal_key", self.credentials())

    def test_a_credential_without_a_value_is_not_rotated(self):
        del self.credentials()["api_secret"]
        with self.assertRaises(state.RotationError):
            self.start("api_secret")


class TestComplete(_Base, unittest.TestCase):
    def test_the_window_must_be_over(self):
        self.start("api_secret")
        with self.assertRaises(state.RotationError):
            self.complete("api_secret", now=NOW + timedelta(days=1))
        self.assertIn("api_secret_previous", self.credentials())

    def test_an_emergency_ends_the_window_early(self):
        self.start("api_secret")
        self.complete("api_secret", now=NOW + timedelta(days=1), emergency=True)
        self.assertNotIn("api_secret_previous", self.credentials())

    def test_an_undeclared_previous_slot_is_removed(self):
        self.start("api_secret")
        self.complete("api_secret", now=NOW + timedelta(days=8))
        self.assertNotIn("api_secret_previous", self.credentials())

    def test_a_declared_previous_slot_is_emptied(self):
        self.start("webhook_secret")
        self.complete("webhook_secret", now=NOW + timedelta(days=4))
        self.assertEqual(self.credentials()["webhook_secret_old"], "")

    def test_a_window_without_a_timezone_counts_as_utc(self):
        self.start("api_secret")
        record = state.stamp(self.document, APP, "api_secret")
        record["grace_until"] = (
            (NOW + timedelta(days=7)).replace(tzinfo=None).isoformat()
        )
        with self.assertRaises(state.RotationError):
            self.complete("api_secret", now=NOW + timedelta(days=1))
        self.complete("api_secret", now=NOW + timedelta(days=8))
        self.assertNotIn("api_secret_previous", self.credentials())

    def test_nothing_to_complete_without_a_start(self):
        with self.assertRaises(state.RotationError):
            self.complete("api_secret", now=NOW)

    def test_a_moved_previous_slot_stops_complete_before_writing(self):
        self.start("api_secret")
        self.role.credentials["api_secret"] = dataclasses.replace(
            self.role.credential("api_secret"), previous="api_secret_moved"
        )
        with self.assertRaises(state.RotationError):
            self.complete("api_secret", now=NOW + timedelta(days=8))
        self.assertEqual(
            self.project.plaintext("api_secret_previous", self.document),
            OLD_VALUES["api_secret"],
        )
        self.assertEqual(
            state.read_stamp(self.document, APP, "api_secret")["phase"],
            state.PHASE_STARTED,
        )


class TestProblems(_Base, unittest.TestCase):
    def problems(self, name: str) -> list[str]:
        return state.problems(
            self.document,
            APP,
            self.role.credential(name),
            vault_handler=self.project.vault,
        )

    def rolled_out(self, name: str) -> None:
        state.stamp(self.document, APP, name)["rolled_out"] = True

    def test_a_started_rotation_is_consistent(self):
        self.start("api_secret")
        self.rolled_out("api_secret")
        self.assertEqual(self.problems("api_secret"), [])

    def test_a_completed_rotation_is_consistent(self):
        self.start("api_secret")
        self.complete("api_secret", now=NOW + timedelta(days=8))
        self.rolled_out("api_secret")
        self.assertEqual(self.problems("api_secret"), [])

    def test_a_step_not_rolled_out_is_reported(self):
        self.start("api_secret")
        self.assertEqual(len(self.problems("api_secret")), 1)

    def test_a_normal_rotation_that_lost_its_previous_value_is_reported(self):
        self.start("api_secret")
        self.rolled_out("api_secret")
        del self.credentials()["api_secret_previous"]
        self.assertEqual(len(self.problems("api_secret")), 1)

    def test_an_emergency_rotation_needs_no_previous_value(self):
        self.start("webhook_secret", emergency=True)
        self.rolled_out("webhook_secret")
        self.assertEqual(self.problems("webhook_secret"), [])

    def test_a_moved_previous_slot_is_reported(self):
        self.start("api_secret")
        self.rolled_out("api_secret")
        self.role.credentials["api_secret"] = dataclasses.replace(
            self.role.credential("api_secret"), previous="api_secret_moved"
        )
        self.assertEqual(len(self.problems("api_secret")), 1)

    def test_an_unchanged_value_is_reported(self):
        self.start("api_secret")
        self.rolled_out("api_secret")
        self.credentials()["api_secret"] = self.credentials()["api_secret_previous"]
        self.assertEqual(len(self.problems("api_secret")), 1)

    def test_an_old_value_left_after_complete_is_reported(self):
        self.start("api_secret")
        previous = self.credentials()["api_secret_previous"]
        self.complete("api_secret", now=NOW + timedelta(days=8))
        self.rolled_out("api_secret")
        self.credentials()["api_secret_previous"] = previous
        self.assertEqual(len(self.problems("api_secret")), 1)

    def test_a_never_rotated_credential_is_reported(self):
        self.assertEqual(len(self.problems("api_secret")), 1)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
