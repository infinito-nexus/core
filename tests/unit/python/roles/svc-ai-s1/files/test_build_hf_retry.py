from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import read_text

from . import PROJECT_ROOT

BUILD = PROJECT_ROOT / "roles" / "svc-ai-s1" / "files" / "shell" / "build.sh"
FIXTURES = Path(__file__).parent / "fixtures"
CHECKPOINTS = ("org/first", "org/second")


class TestBuildHfRetry(unittest.TestCase):
    def _build(self, fails: int) -> tuple[int, list[str]]:
        with tempfile.TemporaryDirectory() as tmp:
            bin_dir = Path(tmp) / "bin"
            bin_dir.mkdir()
            for name in ("apt-get", "mkdir", "pip", "rm", "sleep"):
                shutil.copy(FIXTURES / "ok.sh", bin_dir / name)
            shutil.copy(FIXTURES / "hf.sh", bin_dir / "hf")
            for stub in bin_dir.iterdir():
                stub.chmod(0o755)
            calls = Path(tmp) / "calls"
            calls.touch()
            env = {
                **os.environ,
                "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
                "S1_FLAVOR": "laya",
                "S1_GPU": "false",
                "S1_LAYA_CHECKPOINTS": ",".join(CHECKPOINTS),
                "HF_CALLS": str(calls),
                "HF_FAILS": str(fails),
            }
            result = subprocess.run(
                ["bash", str(BUILD)],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            return result.returncode, read_text(str(calls)).splitlines()

    def test_transient_failures_are_retried(self) -> None:
        rc, calls = self._build(fails=2)
        self.assertEqual(rc, 0)
        self.assertEqual(
            calls,
            [f"download {CHECKPOINTS[0]}"] * 3 + [f"download {CHECKPOINTS[1]}"],
        )

    def test_persistent_failure_stops_the_build(self) -> None:
        rc, calls = self._build(fails=99)
        self.assertNotEqual(rc, 0)
        self.assertGreater(len(calls), 1)
        self.assertEqual(set(calls), {f"download {CHECKPOINTS[0]}"})


if __name__ == "__main__":
    unittest.main()
