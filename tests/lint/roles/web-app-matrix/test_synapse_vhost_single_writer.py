from __future__ import annotations

import os
import unittest

from utils.cache.files import PROJECT_ROOT, iter_project_files, read_text

TASKS_DIR = PROJECT_ROOT / "roles/web-app-matrix/tasks"
SYNAPSE_VHOST_DEST = "lookup('nginx', 'files.domain', MATRIX_SYNAPSE_DOMAIN)"


class TestSynapseVhostSingleWriter(unittest.TestCase):
    def test_no_matrix_task_rewrites_the_front_proxy_synapse_vhost(self) -> None:
        task_files = [
            path
            for path in sorted(iter_project_files(extensions=(".yml",)))
            if path.startswith(f"{TASKS_DIR}{os.sep}")
        ]
        self.assertTrue(task_files, f"no task files found under {TASKS_DIR}")
        writers = [
            os.path.relpath(path, PROJECT_ROOT)
            for path in task_files
            if SYNAPSE_VHOST_DEST in read_text(path)
        ]
        self.assertEqual(
            writers,
            [],
            "svc-stack owns the Synapse vhost; a second writer flips "
            "its content every deploy and forces an OpenResty redeploy",
        )


if __name__ == "__main__":
    unittest.main()
