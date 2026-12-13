from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT
from utils.cache.files import read_text

ROLE = "svc-ai-s1"
BUILD = PROJECT_ROOT / "roles" / ROLE / "files" / "shell" / "build.sh"
STUB = Path(__file__).parent / "fixtures" / "log_call.sh"
STUBBED = ("apt-get", "hf", "mkdir", "pip", "python", "rm")
JEFF_FLAVORS = ("torch", "onnx")
MODEL_FETCHERS = ("hf", "python")
BUILD_ENV = {
    "S1_GPU": "false",
    "S1_JEFF_REPOSITORY": "https://git.example.org/jeff.git",
    "S1_JEFF_REF": "0123456789abcdef",
    "S1_JEFF_MODEL_REPO": "org/jeff",
    "TORCH_VERSION": "9.8.7",
}
IMAGE_DOWNLOAD = 'hf download "${S1_JEFF_MODEL_REPO}" --local-dir /opt/jeff\n'


def _programs(build: str, flavor: str) -> list[str]:
    """Args:
        build: the text of the build script.
        flavor: the S1_FLAVOR it builds.

    Returns:
        The program name of every stubbed call the build makes.
    """
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        bin_dir, script, log = root / "bin", root / "build.sh", root / "calls.log"
        bin_dir.mkdir()
        log.touch()
        script.write_text(build, encoding="utf-8")
        for name in STUBBED:
            (bin_dir / name).symlink_to(STUB)
        done = subprocess.run(
            ["bash", str(script)],
            cwd=root,
            env={
                **BUILD_ENV,
                "S1_FLAVOR": flavor,
                "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
                "STUB_LOG": str(log),
            },
            capture_output=True,
            text=True,
            check=False,
        )
        if done.returncode != 0:
            raise AssertionError(done.stderr)
        written = log.read_text(encoding="utf-8")  # nocheck: cache-read tempdir
    return [line.split()[0] for line in written.splitlines()]


class TestJeffReadsTheStore(unittest.TestCase):
    def test_a_jeff_build_fetches_no_model(self) -> None:
        build = read_text(str(BUILD))
        for flavor in JEFF_FLAVORS:
            with self.subTest(flavor=flavor):
                fetchers = set(_programs(build, flavor)) & set(MODEL_FETCHERS)
                self.assertEqual(fetchers, set())

    def test_negative_control_a_build_time_download_is_caught(self) -> None:
        build = read_text(str(BUILD)) + IMAGE_DOWNLOAD
        self.assertIn("hf", _programs(build, JEFF_FLAVORS[0]))


if __name__ == "__main__":
    unittest.main()
