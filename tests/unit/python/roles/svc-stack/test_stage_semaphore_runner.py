# covers: ** reason: observe recorded it reading the repository as a whole
from __future__ import annotations

import unittest

from tests.lint.ansible.roles.test_stack_batch_admission import (
    back_gate,
    back_reads,
    stage_sets,
)

ROLE = "web-app-semaphore"
RUNNER_REGISTERS = ("semaphore_runner_compose", "semaphore_runner_held")


class TestStageSemaphoreRunner(unittest.TestCase):
    def test_the_backend_reads_the_runner_the_stage_registers(self) -> None:
        reads, staged = back_reads(ROLE), stage_sets(ROLE)
        for name in RUNNER_REGISTERS:
            with self.subTest(name=name):
                self.assertIn(name, reads)
                self.assertIn(name, staged)
        self.assertEqual(back_gate([ROLE]), [])


if __name__ == "__main__":
    unittest.main()
