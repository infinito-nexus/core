# covers: tasks/stages/03_destructor.yml roles/svc-net-keepalived/vars/main.yml roles/test-e2e-cli/tasks/run_one.yml utils/roles/invocations.py
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from utils.cache.yaml import dump_yaml, load_yaml_any
from utils.roles.invocations import (
    DESTRUCTOR_STAGE,
    STAGES_DIR,
    included_roles,
    iter_tasks,
)
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

from . import PROJECT_ROOT

ROLE = "svc-net-keepalived"
TESTED_BEFORE = "web-svc-cdn"
ADDRESS = "192.0.2.10"


@unittest.skipUnless(shutil.which("ansible-playbook"), "ansible-playbook is required")
class TestLastStage(unittest.TestCase):
    def setUp(self) -> None:
        self.work = Path(tempfile.mkdtemp(prefix="keepalived-last-stage-"))
        self.addCleanup(shutil.rmtree, self.work, ignore_errors=True)

    def _step(self) -> dict:
        stage = load_yaml_any(str(PROJECT_ROOT / STAGES_DIR / DESTRUCTOR_STAGE))
        (step,) = [
            task
            for task in iter_tasks(stage)
            if included_roles(task, frozenset({ROLE}), globs=False)[0]
            and task["include_role"]["tasks_from"] == "utils/holds.yml"
        ]
        return step

    def _write_role(self) -> None:
        role = self.work / "roles" / ROLE
        (role / "tasks" / "utils").mkdir(parents=True)
        (role / "vars").mkdir()
        shutil.copyfile(
            PROJECT_ROOT / "roles" / ROLE / ROLE_FILE_VARS_MAIN,
            role / ROLE_FILE_VARS_MAIN,
        )
        dump_yaml(
            role / "tasks" / "utils" / "holds.yml",
            [
                {
                    "ansible.builtin.copy": {
                        "content": "{{ KEEPALIVED_SHARED.address }}",
                        "dest": str(self.work / "asked"),
                        "mode": "0600",
                    }
                }
            ],
        )

    def _play(self) -> subprocess.CompletedProcess[str]:
        host = {
            "ansible_connection": "local",
            "ansible_python_interpreter": sys.executable,
            "applications": {
                ROLE: {"networks": {"shared": {"address": ADDRESS}}},
                TESTED_BEFORE: {"networks": {}},
            },
        }
        dump_yaml(
            self.work / "inventory.yml",
            {"all": {"children": {ROLE: {"hosts": {"server": host}}}}},
        )
        left_by_the_tests = {
            "ansible.builtin.include_vars": {
                "file": str(
                    PROJECT_ROOT / "roles" / TESTED_BEFORE / ROLE_FILE_VARS_MAIN
                )
            }
        }
        dump_yaml(
            self.work / "playbook.yml",
            [
                {
                    "hosts": "all",
                    "gather_facts": False,
                    "tasks": [left_by_the_tests, self._step()],
                }
            ],
        )
        return subprocess.run(
            [
                "ansible-playbook",
                *("-i", str(self.work / "inventory.yml")),
                str(self.work / "playbook.yml"),
            ],
            cwd=PROJECT_ROOT,
            env={
                **os.environ,
                "ANSIBLE_CONFIG": str(PROJECT_ROOT / "ansible.cfg"),
                "ANSIBLE_ROLES_PATH": f"{self.work / 'roles'}:{PROJECT_ROOT / 'roles'}",
                "ANSIBLE_LOCAL_TEMP": str(self.work / "local"),
                "ANSIBLE_REMOTE_TEMP": str(self.work / "remote"),
                "ANSIBLE_NOCOLOR": "1",
            },
            capture_output=True,
            text=True,
            check=False,
        )

    def test_the_address_check_reads_its_own_settings_after_the_cli_tests(
        self,
    ) -> None:
        self._write_role()

        result = self._play()

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        asked = self.work / "asked"
        self.assertEqual(asked.read_text(), ADDRESS)  # nocheck: cache-read tempdir


if __name__ == "__main__":
    unittest.main()
