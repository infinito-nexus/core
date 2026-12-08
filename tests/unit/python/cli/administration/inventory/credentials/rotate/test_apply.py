from __future__ import annotations

import json
import unittest

from cli.administration.inventory.credentials.rotate import apply
from cli.administration.inventory.credentials.rotate.schema import load_role

from ._fixture import APP, FixtureProject


def _extra(action: apply.Action) -> dict:
    return json.loads(action.argv[action.argv.index("-e") + 1])


class _Base:
    hook = False

    def setUp(self):
        self.project = FixtureProject(hook=self.hook)
        self.addCleanup(self.project.cleanup)
        self.role = load_role(self.project.root / "roles", APP)
        self.target = apply.Target(
            project_root=self.project.root,
            inventory_file=self.project.inventory / "devices.yml",
            host="localhost",
            vault_password_file=self.project.password,
        )

    def scopes(self, step: str) -> list[str]:
        credential = self.role.credential("webhook_secret")
        return [
            _extra(action)["sync_scope"]
            for action in apply.plan(self.target, self.role, credential, step)
        ]


class TestWithoutHook(_Base, unittest.TestCase):
    def test_changing_steps_redeploy_the_role_only(self):
        for step in (apply.STEP_START, apply.STEP_COMPLETE):
            with self.subTest(step=step):
                self.assertEqual(self.scopes(step), ["role"])

    def test_verify_probes_the_role(self):
        self.assertEqual(self.scopes(apply.STEP_VERIFY), ["probe"])

    def test_list_runs_nothing(self):
        self.assertEqual(self.scopes(apply.STEP_LIST), [])

    def test_every_run_is_limited_to_the_role(self):
        credential = self.role.credential("api_secret")
        for action in apply.plan(self.target, self.role, credential, apply.STEP_START):
            self.assertEqual(_extra(action)["APPLICATIONS_WHITELIST"], [APP])


class TestWithHook(_Base, unittest.TestCase):
    hook = True

    def test_the_hook_runs_after_the_redeploy(self):
        for step in (apply.STEP_START, apply.STEP_COMPLETE):
            with self.subTest(step=step):
                self.assertEqual(self.scopes(step), ["role", "task"])

    def test_the_hook_replaces_the_probe(self):
        self.assertEqual(self.scopes(apply.STEP_VERIFY), ["task"])

    def test_the_hook_learns_step_credential_and_previous_slot(self):
        credential = self.role.credential("webhook_secret")
        hook = apply.plan(self.target, self.role, credential, apply.STEP_START)[-1]
        extra = _extra(hook)
        self.assertEqual(
            (
                extra["sync_task"],
                extra["rotation_step"],
                extra["rotation_credential"],
                extra["rotation_previous"],
            ),
            ("rotate.yml", "start", "webhook_secret", "webhook_secret_old"),
        )


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
