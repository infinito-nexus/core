# covers: ansible.cfg playbooks/lab/tasks/kubernetes/pod.yml
"""What the lab tries with the pods of a role, against stand-ins of both programs.

The proof is worth something only when it fails for a pod that breaks a rule.
"""

from __future__ import annotations

import unittest

from ._lab import PLAYBOOK, play

GOOD = {
    "STAND_IN_COPIES": "1",
    "STAND_IN_USER": "65534",
    "STAND_IN_INPUT": "yes",
    "STAND_IN_RUNNING": "true",
    "STAND_IN_LOGS": "0",
}


@unittest.skipUnless(PLAYBOOK.is_file(), "ansible-playbook is required")
class TestPods(unittest.TestCase):
    def play(self, **changes: str) -> tuple[int, str]:
        """
        Args:
            changes: what the stand-ins do another way than a good pod.

        Returns:
            The exit status of the tasks and their output.
        """
        programs = {name: f"{name}.sh" for name in ("container", "kubectl")}
        return play("pod.yml", programs, {**GOOD, **changes})

    def test_a_pod_that_keeps_the_rules_passes(self) -> None:
        code, said = self.play()
        self.assertEqual(0, code, said)

    def test_a_role_with_a_pod_on_every_server_passes(self) -> None:
        code, said = self.play(STAND_IN_COPIES="4", STAND_IN_USER="65534 65534")
        self.assertEqual(0, code, said)

    def test_a_pod_that_breaks_one_rule_fails_at_the_task_for_it(self) -> None:
        for task, changes in (
            ("Ask the container for its user", {"STAND_IN_USER": "0"}),
            ("Ask the container for its user", {"STAND_IN_USER": "65534 0"}),
            ("Ask the container for its user", {"STAND_IN_USER": ""}),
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
