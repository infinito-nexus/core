from __future__ import annotations

import unittest

from ._recorded_task import TASK_LOGIN, RecordedTask


class PruneExportsScriptTests(unittest.TestCase):
    def test_the_link_of_the_runner_image_starts_the_prune_of_its_own_tree(self):
        task = RecordedTask(self, ())
        done = task.run(task.link / "prune-exports.sh", TASK_LOGIN)
        self.assertIn(
            "prune exports refused: the task environment lacks EXPORT_S3", done.stderr
        )
        self.assertEqual(done.returncode, 1)


if __name__ == "__main__":
    unittest.main()
