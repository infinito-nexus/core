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
    / "converged.sh"
)
FIXTURES = Path(__file__).parent / "fixtures"


class TestBackupConverged(unittest.TestCase):
    def _run(self, replicas: str) -> subprocess.CompletedProcess[str]:
        with tempfile.TemporaryDirectory() as tmp:
            stub_dir = Path(tmp)
            (stub_dir / "stack_services").write_text(replicas)
            for name in ("docker", "sleep"):
                target = stub_dir / name
                shutil.copy(FIXTURES / f"{name}.sh", target)
                target.chmod(0o755)
            env = dict(os.environ)
            env.update(STUB_DIR=tmp, PATH=f"{tmp}:{env['PATH']}", BASH_ENV="")
            return subprocess.run(
                ["bash", str(SCRIPT), "hermes"],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )

    def test_every_service_at_desired_replicas_converges(self) -> None:
        proc = self._run("1/1\n2/2\n")
        self.assertEqual(proc.returncode, 0)
        self.assertIn("stack hermes converged", proc.stdout)

    def test_a_service_below_desired_replicas_fails(self) -> None:
        proc = self._run("1/1\n0/1\n")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("FAILURE: stack hermes did not converge", proc.stderr)

    def test_a_stack_without_services_fails(self) -> None:
        proc = self._run("")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("FAILURE", proc.stderr)


if __name__ == "__main__":
    unittest.main()
