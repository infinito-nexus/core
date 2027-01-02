from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/web-app-gitea/files/shell/actions/ready.sh"


class TestActionsReadyScript(unittest.TestCase):
    def setUp(self) -> None:
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.keys = Path(work.name)

    def accepts_jobs(self) -> bool:
        done = subprocess.run(
            [str(SCRIPT)],
            env={"PATH": os.environ["PATH"], "DOCKER_CERT_PATH": str(self.keys)},
            check=False,
            timeout=10,
        )
        return done.returncode == 0

    def test_a_runner_takes_no_job_while_the_engine_has_handed_out_no_key(self) -> None:
        self.assertFalse(self.accepts_jobs())
        (self.keys / "key.pem").touch()
        self.assertFalse(self.accepts_jobs())

    def test_a_runner_takes_jobs_once_the_key_is_there(self) -> None:
        (self.keys / "key.pem").write_text("key\n")
        self.assertTrue(self.accepts_jobs())


if __name__ == "__main__":
    unittest.main()
