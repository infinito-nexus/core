from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

SCRIPT = (
    PROJECT_ROOT
    / "scripts"
    / "tests"
    / "deploy"
    / "swarm"
    / "routine"
    / "backup"
    / "04_stack"
    / "rm_wait.sh"
)
FIXTURES = Path(__file__).parent / "fixtures"


class TestBackupRmWait(unittest.TestCase):
    def _run(self, services: tuple[str, ...]) -> subprocess.CompletedProcess[str]:
        with tempfile.TemporaryDirectory() as tmp:
            stub_dir = Path(tmp)
            (stub_dir / "services").write_text(
                "".join(f"{service}\n" for service in services)
            )
            shutil.copy(FIXTURES / "docker.sh", stub_dir / "docker")
            shutil.copy(FIXTURES / "sleep.sh", stub_dir / "sleep")
            env = dict(os.environ)
            env.update(STUB_DIR=tmp, PATH=f"{tmp}:{env['PATH']}", BASH_ENV="")
            return subprocess.run(
                ["bash", str(SCRIPT), "n8n"],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )

    def test_succeeds_when_no_service_of_the_stack_is_listed(self) -> None:
        proc = self._run(())
        self.assertEqual(proc.returncode, 0)

    def test_fails_when_a_service_is_still_listed_after_the_timeout(self) -> None:
        proc = self._run(("n8n_app n8n_net",))
        self.assertEqual(proc.returncode, 1)
        self.assertIn("still listed after 180s", proc.stderr)


if __name__ == "__main__":
    unittest.main()
