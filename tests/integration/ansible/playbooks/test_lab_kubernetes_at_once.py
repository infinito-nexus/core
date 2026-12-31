# covers: ansible.cfg playbooks/lab/tasks/kubernetes/at_once.yml
"""What the lab tries with a pod that connects at once, against a stand-in."""

from __future__ import annotations

import unittest

from ._lab import PLAYBOOK, play

CLOSED, OPEN, NEVER = "1", "0", "never"
PODS = 2


@unittest.skipUnless(PLAYBOOK.is_file(), "ansible-playbook is required")
class TestAtOnce(unittest.TestCase):
    def play(
        self, waits: str, rushes: str = OPEN, step: str = "await-rules"
    ) -> tuple[int, str]:
        """
        Args:
            waits: how a pod with the step ends.
            rushes: how a pod without it ends.
            step: the name of the first step of the app.

        Returns:
            The exit status of the tasks and their output.
        """
        answers = {
            "STAND_IN_WAITS": waits,
            "STAND_IN_RUSHES": rushes,
            "STAND_IN_STEP": step,
        }
        return play(
            "at_once.yml",
            {"kubectl": "_kubectl_at_once.py"},
            answers,
            KUBERNETES_PROOF_PODS=PODS,
        )

    def test_the_step_holds_and_the_window_without_it_is_counted(self) -> None:
        for rushes, count in ((OPEN, f"{PODS} of {PODS}"), (CLOSED, f"0 of {PODS}")):
            with self.subTest(rushes=rushes):
                code, said = self.play(CLOSED, rushes)
                self.assertEqual(0, code, said)
                self.assertIn(count, said)

    def test_a_pod_that_gets_out_or_never_starts_fails_the_proof(self) -> None:
        for waits in (OPEN, NEVER):
            with self.subTest(waits=waits):
                code, said = self.play(waits)
                self.assertNotEqual(0, code)
                self.assertIn("no pod with the step", said.rpartition("TASK [")[2])

    def test_an_app_without_the_step_fails_the_proof(self) -> None:
        code, said = self.play(CLOSED, step="fill-volumes")
        self.assertNotEqual(0, code)
        self.assertIn("Read the step", said.rpartition("TASK [")[2])


if __name__ == "__main__":
    unittest.main()
