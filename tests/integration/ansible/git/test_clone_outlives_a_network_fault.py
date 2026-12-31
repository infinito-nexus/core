# covers: roles/web-app-matrix/tasks/flavor/ansible/02_clone_upstream.yml
# covers: roles/web-app-bluesky/tasks/01_social_app.yml
from __future__ import annotations

import unittest

from tests.utils.git_fault import TIMED_OUT, GitFaultCase
from utils.cache.files import read_text

MATRIX = "roles/web-app-matrix/tasks/flavor/ansible/02_clone_upstream.yml"
BLUESKY = "roles/web-app-bluesky/tasks/01_social_app.yml"


class TestCloneOutlivesANetworkFault(GitFaultCase, unittest.TestCase):
    def test_matrix_checks_out_the_pin_after_one_timeout_per_remote_call(self) -> None:
        rc, output, pinned = self.run_clones(MATRIX, permanent=False, stale={})
        self.assertEqual(rc, 0, output)
        self.assertEqual(read_text(str(pinned)), "pinned")

    def test_bluesky_checks_out_the_pin_after_one_timeout_per_remote_call(self) -> None:
        rc, output, pinned = self.run_clones(BLUESKY, permanent=False, stale={})
        self.assertEqual(rc, 0, output)
        self.assertEqual(read_text(str(pinned)), "pinned")

    def test_a_remote_that_never_answers_still_fails_with_its_reason(self) -> None:
        rc, output, _ = self.run_clones(MATRIX, permanent=True, stale={})
        self.assertNotEqual(rc, 0)
        self.assertIn(TIMED_OUT, output)


if __name__ == "__main__":
    unittest.main()
