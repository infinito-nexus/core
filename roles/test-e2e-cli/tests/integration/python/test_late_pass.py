# covers: roles/test-e2e-cli/** group_vars/** plugins/** utils/**
from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from pathlib import Path

from tests.utils.local_play import by_group, run_plays, write_inventory
from utils.cache.files import read_text
from utils.cache.yaml import dump_yaml, load_yaml_any
from utils.roles.entity.name import entity_name
from utils.roles.mapping import ROLE_FILE_META_TESTS

from . import PROJECT_ROOT

ROLE = "test-e2e-cli"
MARKER = load_yaml_any(str(PROJECT_ROOT / "group_vars/all/05_paths.yml"))[
    "APP_CONTROL_STATE_FILE"
]
TESTS = {
    "web-app-gitea": {},
    "web-app-matomo": {"cli": {"late": True}},
    "web-app-wazuh": {"cli": {"late": True}},
}


class TestTheLatePass(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        (self.work / "group_vars").symlink_to(PROJECT_ROOT / "group_vars")
        role = self.work / "roles" / ROLE
        shutil.copytree(PROJECT_ROOT / "roles" / ROLE, role)
        dump_yaml(
            role / "tasks/run_one.yml",
            [
                {
                    "ansible.builtin.lineinfile": {
                        "path": "{{ RECORD }}",
                        "line": "{{ application_id }}",
                        "create": True,
                        "mode": "0600",
                    }
                }
            ],
        )
        for name, tests in TESTS.items():
            template = self.work / "roles" / name / "templates/test.env.j2"
            template.parent.mkdir(parents=True)
            template.touch()
            dump_yaml(self.work / "roles" / name / ROLE_FILE_META_TESTS, tests)
        (self.work / "bin").mkdir()
        (self.work / "bin/python3").symlink_to(shutil.which("true"))

    def _pause(self, name: str, state: str) -> None:
        instance = self.work / "compose" / entity_name(name)
        instance.mkdir(parents=True, exist_ok=True)
        (instance / MARKER).write_text(f"{state}\n")

    def _ran(self, **given: object) -> list[str]:
        """
        Args:
            given: the variables the stage hands to the role.

        Returns:
            The roles whose test ran, in order.
        """
        record = Path(tempfile.mkdtemp(dir=self.work)) / "ran"
        record.write_text("")
        write_inventory(self.work, by_group({"node-1": TESTS}), {"node-1": {}})
        play = {
            "hosts": "all",
            "gather_facts": False,
            "tasks": [{"ansible.builtin.include_role": {"name": ROLE}, "vars": given}],
        }
        green, output = run_plays(
            self.work,
            [play],
            {
                "RECORD": str(record),
                "DIR_COMPOSITIONS": f"{self.work}/compose/",
                "TEST_E2E_CLI_STAGE_BASE_DIR": f"{self.work}/stage",
            },
            PATH=f"{self.work / 'bin'}:{os.environ['PATH']}",
        )
        self.assertTrue(green, output)
        return read_text(str(record)).split()

    def test_each_pass_runs_its_own_tests(self) -> None:
        self.assertEqual(["web-app-gitea"], self._ran())
        self.assertEqual(
            ["web-app-matomo", "web-app-wazuh"], self._ran(TEST_E2E_CLI_LATE=True)
        )

    def test_the_late_pass_leaves_out_what_the_operator_paused(self) -> None:
        self._pause("web-app-matomo", "started")
        self._pause("web-app-wazuh", "stopped")
        self.assertEqual(["web-app-matomo"], self._ran(TEST_E2E_CLI_LATE=True))


if __name__ == "__main__":
    unittest.main()
