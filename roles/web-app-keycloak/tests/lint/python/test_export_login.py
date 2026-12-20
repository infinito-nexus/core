from __future__ import annotations

import copy
import importlib
import re
import unittest

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

_unit = importlib.import_module(
    "roles.web-app-keycloak.tests.unit.python.test_export_login"
)
ROLE_DIR = _unit.ROLE_DIR
LOGIN = _unit.LOGIN
ROLE_VARS = load_yaml_any(str(ROLE_DIR / ROLE_FILE_VARS_MAIN))
KV_TASKS = PROJECT_ROOT / "roles/web-app-openbao/tasks/utils/kv.yml"
EXPORT_TASK_PY = PROJECT_ROOT / "roles/web-app-semaphore/files/python/export_task.py"


def argv_findings(tasks: list[dict]) -> list[str]:
    """
    Args:
        tasks: the tasks of the OpenBao key helper.

    Returns:
        Every task that puts the key's data into its command or logs it.
    """
    findings = [
        f"{task['name']} puts the data into its command"
        for task in tasks
        if "openbao_kv_data" in str(task.get("ansible.builtin.shell", {}).get("cmd"))
    ]
    findings.extend(
        f"{task['name']} logs"
        for task in tasks
        if "ansible.builtin.shell" in task
        and task.get("no_log") != "{{ MASK_CREDENTIALS_IN_LOGS | bool }}"
    )
    return findings


class TestExportLogin(unittest.TestCase):
    def test_the_login_lands_where_the_export_task_reads_it(self) -> None:
        login = ROLE_VARS[LOGIN]
        script = read_text(str(EXPORT_TASK_PY))
        mount = re.search(r'^PLATFORM_MOUNT = "([^"]+)"', script, re.MULTILINE)
        path = re.search(r'^KEYCLOAK_LOGIN_PATH = "([^"]+)"', script, re.MULTILINE)
        self.assertEqual(
            (login["mount"], login["path"]), (mount.group(1), path.group(1))
        )
        self.assertEqual(
            login["data"],
            {
                "client_id": "{{ KEYCLOAK_EXPORT_CLIENT_ID }}",
                "client_secret": "{{ KEYCLOAK_EXPORT_CLIENT_SECRET }}",
            },
        )
        self.assertIn("read_all(PLATFORM_MOUNT, KEYCLOAK_LOGIN_PATH)", script)
        for field in login["data"]:
            self.assertIn(f'client["{field}"]', script)

    def test_the_secret_travels_on_stdin_and_never_reaches_a_log(self) -> None:  # nocheck: test.text-presence -- analyses the parsed kv tasks, negative control below  # fmt: skip
        tasks = load_yaml_any(str(KV_TASKS))
        self.assertEqual(argv_findings(tasks), [])

    def test_the_argv_check_catches_data_in_the_command(self) -> None:
        tasks = copy.deepcopy(load_yaml_any(str(KV_TASKS)))
        write = next(t for t in tasks if t["name"].startswith("🔐 Write"))
        write["ansible.builtin.shell"]["cmd"] += " {{ openbao_kv_data | to_json }}"
        write["no_log"] = False
        self.assertEqual(len(argv_findings(tasks)), 2)


if __name__ == "__main__":
    unittest.main()
