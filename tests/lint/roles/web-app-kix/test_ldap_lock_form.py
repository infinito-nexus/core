from __future__ import annotations

import unittest

from ansible.parsing.dataloader import DataLoader

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_FORMS, ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles" / "web-app-kix"
FORMS = ROLE / ROLE_FILE_META_FORMS
VARS = ROLE / ROLE_FILE_VARS_MAIN
TASKS = ROLE / "tasks" / "00_core.yml"
LOCK_TEMPLATE = ROLE / "templates" / "auth_ldap.conf.j2"
DRIFT = "tasks/utils/forms/drift.yml"


def _steps() -> list[dict]:
    tasks = DataLoader().load_from_file(str(TASKS), trusted_as_template=True)
    return [step for task in tasks for step in task.get("block", [task])]


def _index(tasks: list[dict], predicate) -> int:
    return next(index for index, task in enumerate(tasks) if predicate(task))


class TestTheLockedFileCarriesTheSink(unittest.TestCase):
    def test_the_spec_checks_the_map_the_form_manages(self) -> None:
        source = load_yaml_any(str(FORMS))["ldap"]["fields"]["contact_sync"]["source"]
        self.assertEqual(
            f"{{{{ lookup('config', application_id, '{source}') }}}}",
            load_yaml_any(str(VARS))["KIX_LDAP_CONTACT_SYNC"],
        )


class TestTheDeployReportsBeforeItWrites(unittest.TestCase):
    def test_the_file_is_read_and_reported_before_it_is_rendered(self) -> None:
        tasks = _steps()
        read = _index(
            tasks,
            lambda task: (
                "KIX_AUTH_LDAP_LOCK_HOST_PATH"
                in str(task.get("ansible.builtin.slurp", {}))
            ),
        )
        report = _index(
            tasks,
            lambda task: DRIFT in str(task.get("ansible.builtin.include_tasks", "")),
        )
        render = _index(
            tasks,
            lambda task: any(
                entry.get("src") == LOCK_TEMPLATE.name
                for entry in task.get("vars", {}).get("role_templates", [])
            ),
        )
        self.assertLess(read, report)
        self.assertLess(report, render)


if __name__ == "__main__":
    unittest.main()
