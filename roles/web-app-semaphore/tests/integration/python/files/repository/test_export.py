from __future__ import annotations

import unittest

from ._recorded_task import TASK_LOGIN, RecordedTask


class ExportScriptTests(unittest.TestCase):
    def test_the_link_of_the_runner_image_starts_the_export_of_its_own_tree(self):
        task = RecordedTask(self, ())
        done = task.run(task.link / "export.sh", TASK_LOGIN)
        self.assertIn(
            "export refused: the task environment lacks WORKSPACE", done.stderr
        )
        self.assertEqual(done.returncode, 1)


if __name__ == "__main__":
    unittest.main()
