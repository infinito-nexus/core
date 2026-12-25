from __future__ import annotations

import os
import shlex
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/svc-ai-nllb-engine/files/shell/build.sh"
RECORD = Path(__file__).parent / "fixtures" / "record.sh"


class TestBuild(unittest.TestCase):
    def build(self, gpu: str, failing: str) -> tuple[int, list[list[str]]]:
        """
        Args:
            gpu: whether the deploy resolved a usable GPU.
            failing: the program that fails.

        Returns:
            The exit status and the arguments of every pip call.
        """
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "pip").symlink_to(RECORD)
            log = root / "calls.log"
            built = subprocess.run(
                ["bash", str(SCRIPT)],
                env={
                    "PATH": f"{root}{os.pathsep}{os.environ['PATH']}",
                    "STUB_LOG": str(log),
                    "STUB_FAIL": failing,
                    "NLLB_GPU": gpu,
                    "TORCH_VERSION": "9.8.7",
                },
                capture_output=True,
                text=True,
                check=False,
            )
            lines = log.read_text().splitlines()  # nocheck: cache-read tempdir
        return built.returncode, [shlex.split(line)[2:] for line in lines]

    def test_only_a_host_without_a_gpu_gets_the_cpu_wheel_of_torch(self) -> None:
        for gpu, cpu_wheel in (("true", False), ("false", True)):
            with self.subTest(gpu=gpu):
                code, calls = self.build(gpu, failing="")
                self.assertEqual(code, 0)
                self.assertEqual(
                    any(arg.endswith("/whl/cpu") for arg in calls[0]), cpu_wheel
                )

    def test_a_rebuild_installs_the_same_version_of_every_package(self) -> None:
        _code, calls = self.build("true", failing="")
        packages = [
            arg for call in calls for arg in call[1:] if not arg.startswith("-")
        ]
        self.assertGreater(len(packages), 1)
        self.assertEqual([name for name in packages if "==" not in name], [])

    def test_a_failed_torch_install_fails_the_build_before_the_runtime(self) -> None:
        code, calls = self.build("false", failing="pip")
        self.assertNotEqual(code, 0)
        self.assertEqual(len(calls), 1, calls)


if __name__ == "__main__":
    unittest.main()
