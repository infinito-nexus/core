# covers: ansible.cfg playbooks/lab/tasks/kubernetes/pod.yml
"""What the lab tries with the pods of a role, against stand-ins of both programs.

The proof is worth something only when it fails for a pod that breaks a rule.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import read_text
from utils.cache.yaml import dump_yaml

from . import PROJECT_ROOT

TASKS = PROJECT_ROOT / "playbooks/lab/tasks/kubernetes/pod.yml"
FIXTURES = Path(__file__).with_name("fixtures") / "lab"
PLAYBOOK = Path(sys.executable).with_name("ansible-playbook")


@unittest.skipUnless(PLAYBOOK.is_file(), "ansible-playbook is required")
class TestPods(unittest.TestCase):
    def play(self, **changes: str) -> tuple[int, str]:
        """
        Args:
            changes: what the stand-ins do another way than a good pod.

        Returns:
            The exit status of the tasks and their output.
        """
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for name in ("container", "kubectl"):
                (root / name).write_text(read_text(str(FIXTURES / f"{name}.sh")))
                (root / name).chmod(0o755)
            answers = {
                "PATH": f"{root}{os.pathsep}{os.environ['PATH']}",
                "STAND_IN_STATE": str(root),
                "STAND_IN_USER": "65534",
                "STAND_IN_INPUT": "yes",
                "STAND_IN_RUNNING": "true",
                "STAND_IN_LOGS": "0",
                **changes,
            }
            play = {
                "hosts": "localhost",
                "connection": "local",
                "gather_facts": False,
                "environment": answers,
                "vars": {
                    "ansible_python_interpreter": sys.executable,
                    "proof": {"role": "web-app-x", "service": "app"},
                },
                "tasks": [{"ansible.builtin.include_tasks": str(TASKS)}],
            }
            dump_yaml(root / "play.yml", [play])
            done = subprocess.run(
                [str(PLAYBOOK), "-i", "localhost,", str(root / "play.yml")],
                cwd=str(PROJECT_ROOT),
                env={
                    **os.environ,
                    "ANSIBLE_CONFIG": str(PROJECT_ROOT / "ansible.cfg"),
                    "ANSIBLE_HOME": str(root / "ansible-home"),
                    "ANSIBLE_NOCOLOR": "1",
                },
                capture_output=True,
                text=True,
                check=False,
            )
        return done.returncode, done.stdout + done.stderr

    def test_a_pod_that_keeps_the_rules_passes(self) -> None:
        code, said = self.play()
        self.assertEqual(0, code, said)

    def test_a_pod_that_breaks_one_rule_fails_at_the_task_for_it(self) -> None:
        for task, changes in (
            ("Ask the container for its user", {"STAND_IN_USER": "0"}),
            ("Hand a command an input", {"STAND_IN_INPUT": ""}),
            ("Hand a command a variable", {"STAND_IN_VARIABLE": "OTHER=second"}),
            ("Read the last lines of its log", {"STAND_IN_LOGS": "1"}),
            ("Ask whether it runs again", {"STAND_IN_RUNNING": "false"}),
            ("refuses a pod that runs as root", {"STAND_IN_ACCEPTS": "yes"}),
        ):
            with self.subTest(task=task):
                code, said = self.play(**changes)
                self.assertNotEqual(0, code)
                self.assertIn(task, said.rpartition("TASK [")[2])


if __name__ == "__main__":
    unittest.main()
