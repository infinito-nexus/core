# covers: roles/web-app-bigbluebutton/tasks/02_administrator.yml
# covers: roles/web-app-discourse/tasks/stack_host/04_rbac.yml
# covers: roles/web-app-espocrm/tasks/03_rbac.yml
# covers: roles/web-app-gitlab/tasks/utils/rbac.yml
# covers: roles/web-app-homeassistant/tasks/utils/ldap.yml
# covers: roles/web-app-litellm/tasks/01_rbac.yml
# covers: roles/web-app-mailu/tasks/02_manager_ops/rbac_reconcile.yml
# covers: roles/web-app-matomo/tasks/10_rbac.yml
# covers: roles/web-app-matrix/tasks/01_rbac_administrator.yml
# covers: roles/web-app-mattermost/tasks/05_rbac.yml
# covers: roles/web-app-moodle/tasks/07_rbac.yml
# covers: roles/web-app-peertube/tasks/05_rbac.yml
# covers: roles/web-app-penpot/tasks/02_rbac.yml
# covers: roles/web-app-pixelfed/tasks/06_rbac.yml
# covers: roles/web-app-shopware/tasks/06_rbac.yml
# covers: roles/web-app-stalwart/tasks/admin_role.yml
# covers: roles/web-app-suitecrm/tasks/03_rbac.yml
# covers: roles/web-app-taiga/tasks/03_rbac.yml
# covers: roles/web-app-weblate/tasks/utils/rbac.yml
# covers: roles/sys-ctl-mtn-rbac-sync/files/python/hook_runner.py
# covers: roles/sys-ctl-mtn-rbac-sync/vars/main.yml
"""What a sign-in creates or grants is settled by the next run of the timer.

The runner compares the members of the roles only. It sees neither the account a
first sign-in creates nor a role a sign-in grants to somebody who joined and left
between two runs.
"""

from __future__ import annotations

import json
import subprocess
import tempfile
import types
import unittest
from pathlib import Path

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

from . import PROJECT_ROOT

ROLES = PROJECT_ROOT / "roles"
RUNNER = ROLES / "sys-ctl-mtn-rbac-sync"
TIMER_INTERVAL_SECONDS = 15 * 60
MEMBER = {"username": "alice", "email": "alice@example.org", "name": "Alice"}
WAITING = {
    "web-app-bigbluebutton": "tasks/02_administrator.yml",
    "web-app-gitlab": "tasks/utils/rbac.yml",
    "web-app-litellm": "tasks/01_rbac.yml",
    "web-app-mailu": "tasks/02_manager_ops/rbac_reconcile.yml",
    "web-app-matrix": "tasks/01_rbac_administrator.yml",
    "web-app-mattermost": "tasks/05_rbac.yml",
    "web-app-peertube": "tasks/05_rbac.yml",
    "web-app-penpot": "tasks/02_rbac.yml",
    "web-app-pixelfed": "tasks/06_rbac.yml",
    "web-app-shopware": "tasks/06_rbac.yml",
    "web-app-stalwart": "tasks/admin_role.yml",
    "web-app-suitecrm": "tasks/03_rbac.yml",
    "web-app-taiga": "tasks/03_rbac.yml",
    "web-app-weblate": "tasks/utils/rbac.yml",
}
GRANTING = {
    "web-app-discourse": "tasks/stack_host/04_rbac.yml",
    "web-app-espocrm": "tasks/03_rbac.yml",
    "web-app-homeassistant": "tasks/utils/ldap.yml",
    "web-app-matomo": "tasks/10_rbac.yml",
    "web-app-moodle": "tasks/07_rbac.yml",
    "web-app-taiga": "tasks/03_rbac.yml",
}


class App:
    """The container of an application whose hook gives the role to a member with an account."""

    def __init__(self, member: bool) -> None:
        """
        Args:
            member: whether the one user is a member of the role.
        """
        self.member = member
        self.signed_in = False
        self.has_role = False

    def __call__(self, argv: list[str], **_kwargs) -> subprocess.CompletedProcess:
        """Stand in for ``subprocess.run``.

        Args:
            argv: the command line of the runner.
        """
        if argv[1:2] == ["ps"]:
            return subprocess.CompletedProcess(argv, 0, stdout="cid app\n", stderr="")
        self.has_role = self.member and self.signed_in
        return subprocess.CompletedProcess(argv, 0, stdout=b"UNCHANGED\n", stderr=b"")


def _runner() -> types.ModuleType:
    module = types.ModuleType("hook_runner")
    path = RUNNER / "files/python/hook_runner.py"
    exec(compile(read_text(str(path)), str(path), "exec"), module.__dict__)
    return module


def _hook(role: str, tasks: str) -> dict:
    """
    Args:
        role: the role whose task registers the hook.
        tasks: its task file.

    Returns:
        The hook as the runner reads it.
    """
    (declared,) = [
        task["vars"]
        for task in load_yaml_any(str(ROLES / role / tasks))
        if "rbac_sync_skip_unchanged" in task.get("vars", {})
    ]
    return {
        "application_id": role,
        "kind": declared["rbac_sync_kind"],
        "roles": ["administrator"],
        "attributes": [],
        "container": {"name": "app"},
        "user": "",
        "argv": ["app"],
        "script": "",
        "env": {},
        "members_env": [],
        "skip_unchanged": declared["rbac_sync_skip_unchanged"],
    }


class TestRbacFirstSignIn(unittest.TestCase):
    def after_the_next_run(self, role: str, tasks: str, app: App, seen: dict) -> bool:
        """
        Args:
            role: the role whose hook runs.
            tasks: its task file.
            app: the application; its user signs in after the first run.
            seen: the members both runs of the timer see.

        Returns:
            Whether the user holds the role after the second run.
        """
        runner = _runner()
        refresh = load_yaml_any(str(RUNNER / ROLE_FILE_VARS_MAIN))[
            "RBAC_SYNC_REFRESH_SECONDS"
        ]
        config = {"container_bin": "container", "timeout_seconds": 60}
        with tempfile.TemporaryDirectory() as folder:
            place = Path(folder)
            hook = json.loads(json.dumps(_hook(role, tasks)))
            runner.run_hook(config, place, hook, seen, True, app, 0)
            self.assertFalse(app.has_role)

            app.signed_in = True
            app.has_role = not app.member
            now = TIMER_INTERVAL_SECONDS
            if not runner.unchanged_since(place, hook, seen, now, refresh):
                runner.run_hook(config, place, hook, seen, False, app, now)
            return app.has_role

    def test_the_role_arrives_with_the_next_run_of_the_timer(self) -> None:
        for role, tasks in WAITING.items():
            with self.subTest(role=role):
                self.assertTrue(
                    self.after_the_next_run(
                        role, tasks, App(member=True), {"administrator": [MEMBER]}
                    )
                )

    def test_a_role_from_a_sign_in_ends_when_its_holder_left_before_the_run(
        self,
    ) -> None:
        for role, tasks in GRANTING.items():
            with self.subTest(role=role):
                self.assertFalse(
                    self.after_the_next_run(
                        role, tasks, App(member=False), {"administrator": []}
                    )
                )


if __name__ == "__main__":
    unittest.main()
