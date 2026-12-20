from __future__ import annotations

import importlib
import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

_unit = importlib.import_module(
    "roles.web-app-openbao.tests.unit.python.test_credential_rotation"
)
leaf_tasks_of = _unit.leaf_tasks_of
TASKS_DIR = PROJECT_ROOT / "roles/web-app-openbao" / "tasks"


def tasks_of(name: str) -> list[dict]:
    return load_yaml_any(str(TASKS_DIR / name))


class TestAppliedStateIsReadBeforeTheConfigIsRendered(unittest.TestCase):
    def test_the_state_read_precedes_the_backend_include(self):
        tasks = tasks_of("00_core.yml")
        state_read = next(
            i
            for i, task in enumerate(tasks)
            if task.get("ansible.builtin.slurp", {})
            .get("src", "")
            .endswith("OPENBAO_APPLIED_STATE_HOST }}")
        )
        backend = next(
            i
            for i, task in enumerate(tasks)
            if task.get("include_role")
            == {"name": "svc-stack", "tasks_from": "consumer/back.yml"}
        )
        self.assertLess(state_read, backend)


class TestAppRoleLoginToleratesRotation(unittest.TestCase):
    def test_the_rotation_pass_runs_before_the_token_is_dropped(self):
        tasks = leaf_tasks_of("01_init.yml")
        rotate = next(
            i
            for i, task in enumerate(tasks)
            if task.get("ansible.builtin.include_tasks", {}) == "06_rotate.yml"
        )
        drop = next(
            i
            for i, task in enumerate(tasks)
            if "token revoke -self" in str(task.get("ansible.builtin.shell", ""))
        )
        self.assertLess(rotate, drop)


class TestTheRecoveryKeyIsKeptAndUsable(unittest.TestCase):
    def test_the_key_is_loaded_before_the_logins_that_may_need_it(self):
        tasks = tasks_of("01_init.yml")
        load = next(
            i
            for i, task in enumerate(tasks)
            if task.get("ansible.builtin.include_role", {}).get("tasks_from")
            == "01_load.yml"
        )
        login = next(
            i
            for i, task in enumerate(tasks)
            if task.get("register") == "openbao_approle_login"
        )
        self.assertLess(load, login)

    def test_the_recovery_path_ends_by_rebuilding_the_approle(self):
        tasks = tasks_of("utils/recover.yml")
        self.assertEqual(
            tasks[-1]["ansible.builtin.include_tasks"],
            "../02_auth.yml",
            "minting a root token without re-pinning leaves the deploy no better off",
        )


class TestTheAppliedStateIsRecorded(unittest.TestCase):
    def test_the_record_is_the_last_thing_the_rotation_does(self):
        tasks = tasks_of("06_rotate.yml")
        record = next(
            i for i, task in enumerate(tasks) if "ansible.builtin.copy" in task
        )
        self.assertEqual(record, len(tasks) - 1)


if __name__ == "__main__":
    unittest.main()
