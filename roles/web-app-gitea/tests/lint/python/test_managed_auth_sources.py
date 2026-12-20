from __future__ import annotations

import importlib
import re
import unittest

from ansible.parsing.dataloader import DataLoader

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_str

_unit = importlib.import_module(
    "roles.web-app-gitea.tests.unit.python.test_managed_auth_sources"
)
ARGS = _unit.ARGS
VARS = _unit.VARS

ROLE = PROJECT_ROOT / "roles" / "web-app-gitea"
LDAP_SETUP = ROLE / "tasks" / "setup" / "ldap.yml"
OAUTH_SETUP = ROLE / "tasks" / "setup" / "oauth_source.yml"
FINGERPRINT_SQL = ROLE / "files" / "sql" / "oauth-source-fingerprint.sql"
RESTART = "tasks/utils/restart.yml"


def _tasks(path) -> list[dict]:
    return DataLoader().load_from_file(str(path), trusted_as_template=True)


def _index(tasks: list[dict], predicate) -> int:
    return next(index for index, task in enumerate(tasks) if predicate(task))


def _fingerprint(tasks: list[dict], register: str) -> int:
    return _index(
        tasks,
        lambda task: (
            task.get("register") == register
            and FINGERPRINT_SQL.name in str(task.get("database_query", {}))
        ),
    )


def _reloads_after_write(tasks: list[dict]) -> bool:
    loaded = _fingerprint(tasks, "gitea_oauth_source_loaded")
    oidc = _index(tasks, lambda task: "setup/oidc.yml" in str(task))
    stored = _fingerprint(tasks, "gitea_oauth_source_stored")
    restarts = [
        index
        for index, task in enumerate(tasks)
        if RESTART in str(task.get("include_tasks", ""))
    ]
    if not restarts or not loaded < oidc < stored < restarts[0]:
        return False
    gate = " ".join(tasks[restarts[0]].get("when", []))
    return (
        "gitea_oauth_source_stored.rows != gitea_oauth_source_loaded.rows" in gate
        and "gitea_oauth_source_loaded.rows | length > 0" in gate
    )


class TestEveryWrittenSettingComesFromItsForm(unittest.TestCase):
    def test_no_cli_argument_reads_the_inventory_around_its_form(self) -> None:
        role_vars = load_yaml_str(read_text(str(VARS)))
        for args, _sink in ARGS.values():
            with self.subTest(args=args):
                self.assertEqual(
                    [],
                    [
                        arg
                        for arg in role_vars[args]
                        if re.search(r"LDAP\.|OIDC\.|RBAC\.|lookup\(", arg)
                    ],
                )


class TestTheRunningGiteaLoadsTheStoredOAuthSource(unittest.TestCase):
    def test_a_changed_oauth_source_restarts_gitea_after_the_write(self) -> None:
        self.assertTrue(_reloads_after_write(_tasks(OAUTH_SETUP)))

    def test_negative_control_a_write_without_restart_is_caught(self) -> None:
        tasks = [
            task
            for task in _tasks(OAUTH_SETUP)
            if RESTART not in str(task.get("include_tasks", ""))
        ]
        self.assertFalse(_reloads_after_write(tasks))


class TestTheDeployReportsBeforeItWrites(unittest.TestCase):
    def test_the_oauth_drift_runs_before_the_oidc_setup(self) -> None:
        tasks = _tasks(OAUTH_SETUP)
        drift = _index(tasks, lambda task: "setup/drift.yml" in str(task))
        oidc = _index(tasks, lambda task: "setup/oidc.yml" in str(task))
        self.assertLess(drift, oidc)

    def test_the_ldap_drift_reads_the_kept_source_before_the_write(self) -> None:
        tasks = _tasks(LDAP_SETUP)
        plan = _index(tasks, lambda task: "gitea_ldap_source_plan" in str(task))
        drift = _index(tasks, lambda task: "setup/drift.yml" in str(task))
        writes = [
            index
            for index, task in enumerate(tasks)
            if "add-ldap" in str(task) or "update-ldap" in str(task)
        ]
        self.assertLess(plan, drift)
        self.assertLess(drift, min(writes))


if __name__ == "__main__":
    unittest.main()
