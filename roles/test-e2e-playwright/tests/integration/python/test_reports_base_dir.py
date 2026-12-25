from __future__ import annotations

import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from utils.cache.yaml import dump_yaml, load_yaml_any
from utils.roles.invocations import iter_tasks

from . import PROJECT_ROOT, ROLE

TASKS = ROLE / "tasks" / "01_setup" / "orchestrate.yml"
VARIABLE = "TEST_E2E_PLAYWRIGHT_REPORTS_BASE_DIR"


def _mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


@unittest.skipUnless(shutil.which("ansible-playbook"), "ansible-playbook is required")
class TestReportsBaseDir(unittest.TestCase):
    def setUp(self) -> None:
        work = tempfile.TemporaryDirectory(prefix="playwright_reports_")
        self.addCleanup(work.cleanup)
        self.work = Path(work.name)
        self.state = self.work / "infinito"
        self.base = self.state / "logs" / "test-e2e-playwright"

    def deploy(self) -> None:
        tasks = [
            task
            for task in iter_tasks(load_yaml_any(str(TASKS), default_if_missing=[]))
            if VARIABLE in str(task.get("ansible.builtin.file"))
        ]
        dump_yaml(
            self.work / "play.yml",
            [
                {
                    "name": "The role's report folders",
                    "hosts": "localhost",
                    "connection": "local",
                    "gather_facts": False,
                    "vars": {
                        "ansible_python_interpreter": sys.executable,
                        VARIABLE: str(self.base),
                    },
                    "tasks": tasks,
                }
            ],
        )
        result = subprocess.run(
            ["ansible-playbook", "-i", "localhost,", str(self.work / "play.yml")],
            cwd=str(PROJECT_ROOT),
            env={
                **os.environ,
                "ANSIBLE_CONFIG": str(PROJECT_ROOT / "ansible.cfg"),
                "ANSIBLE_LOCAL_TEMP": str(self.work / "ansible-local"),
                "ANSIBLE_REMOTE_TEMP": str(self.work / "ansible-remote"),
                "ANSIBLE_NOCOLOR": "1",
            },
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def assert_only_the_reports_are_closed(self) -> None:
        self.assertEqual(_mode(self.base), 0o700)
        for parent in (self.state, self.state / "logs"):
            with self.subTest(parent=parent.name):
                self.assertEqual(_mode(parent), 0o755)

    def test_a_first_deploy_closes_the_reports_and_leaves_the_parents_open(self):
        self.deploy()
        self.assert_only_the_reports_are_closed()

    def test_a_later_deploy_closes_a_folder_that_was_open(self):
        self.base.mkdir(parents=True)
        for path in (self.state, self.base.parent, self.base):
            path.chmod(0o755)
        (self.base / "web-app-x").mkdir()
        self.deploy()
        self.assert_only_the_reports_are_closed()
        self.assertTrue((self.base / "web-app-x").is_dir())
