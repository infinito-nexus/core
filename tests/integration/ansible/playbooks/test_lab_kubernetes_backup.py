# covers: ansible.cfg playbooks/lab/tasks/kubernetes/backup.yml tests/integration/ansible/playbooks/fixtures/lab/**

from __future__ import annotations

import unittest

from ._lab import PLAYBOOK, play

GOOD = {
    "STAND_IN_COPIES": "1",
    "STAND_IN_INPUT": "yes",
    "STAND_IN_BACKUP": "works",
    "STAND_IN_RESTORE": "works",
}
PLACES = ("marker", "backups", "recover", "settings")


@unittest.skipUnless(PLAYBOOK.is_file(), "ansible-playbook is required")
class TestBackup(unittest.TestCase):
    def play(self, **changes: str) -> tuple[int, str]:
        """
        Args:
            changes: what the stand-ins do another way than a good backup.

        Returns:
            The exit status of the tasks and their output.
        """
        programs = {
            "container": "container.sh",
            "systemctl": "systemctl.sh",
            "recover": "_recover.py",
        }
        proof = {name: f"{{{{ playbook_dir }}}}/{name}" for name in PLACES}
        return play(
            "backup.yml", programs, {**GOOD, **changes}, proof={"unit": "x", **proof}
        )

    def test_a_marker_that_comes_back_passes(self) -> None:
        code, said = self.play()
        self.assertEqual(0, code, said)

    def test_a_step_that_does_not_work_fails_at_the_task_for_it(self) -> None:
        for task, changes in (
            ("Start the backup", {"STAND_IN_BACKUP": "fails"}),
            ("Look for the finished backup", {"STAND_IN_BACKUP": "unfinished"}),
            ("back from that backup", {"STAND_IN_RESTORE": "fails"}),
            ("Compare the marker", {"STAND_IN_RESTORE": "brings nothing"}),
        ):
            with self.subTest(task=task):
                code, said = self.play(**changes)
                self.assertNotEqual(0, code)
                self.assertIn(task, said.rpartition("TASK [")[2])


if __name__ == "__main__":
    unittest.main()
