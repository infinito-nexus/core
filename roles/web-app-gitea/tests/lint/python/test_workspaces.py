from __future__ import annotations

import importlib
import unittest

_unit = importlib.import_module("roles.web-app-gitea.tests.unit.python.test_workspaces")
ROLE_DIR = _unit.ROLE_DIR
STORE = _unit.STORE
_store_body = _unit._store_body
_tasks = _unit._tasks
WORKSPACES_SETUP = ROLE_DIR / "tasks" / "setup" / "workspaces.yml"


def _bot_refuses(body):
    """
    Args:
        body: an ``EditUserOption`` body for ``PATCH /admin/users/<bot>``.

    Returns:
        Whether Gitea 28 answers it with "a bot account cannot have a password
        or authentication source": ``UpdateAuth`` in services/user/update.go
        refuses a bot a non-empty password or login_name and a non-zero
        source_id.
    """
    return bool(
        body.get("password")
        or int(body.get("source_id") or 0) != 0
        or body.get("login_name")
    )


class TestWorkspaceSwitch(unittest.TestCase):
    def test_the_store_body_carries_nothing_gitea_refuses_a_bot(self):
        self.assertFalse(_bot_refuses(_store_body()))

    def test_negative_control_an_auth_field_for_the_bot_is_caught(self):
        for field, value in (
            ("login_name", STORE),
            ("source_id", 1),
            ("password", "secret"),
        ):
            with self.subTest(field=field):
                self.assertTrue(_bot_refuses({**_store_body(), field: value}))

    def test_every_change_of_the_setup_is_gated_by_the_plan(self):
        for task in _tasks(WORKSPACES_SETUP):
            name = task["name"]
            with self.subTest(task=name):
                if (
                    "Read the workspace organization before" in name
                    or "Plan the remaining" in name
                ):
                    continue
                self.assertTrue(task.get("when"), f"{name} runs on every deploy")


if __name__ == "__main__":
    unittest.main()
