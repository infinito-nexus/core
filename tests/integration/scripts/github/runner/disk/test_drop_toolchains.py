# covers: scripts/github/runner/disk/drop_toolchains.sh
from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "scripts/github/runner/disk/drop_toolchains.sh"
DROPPED = (
    "etc/skel/.rustup",
    "home/runner/.cargo",
    "home/linuxbrew",
    "opt/microsoft",
    "usr/local/julia9.9",
    "usr/local/share/chromedriver-linux64",
    "usr/share/gradle-9.9",
    "usr/share/swift",
)
KEPT = (
    "etc/skel/.profile",
    "home/runner/work",
    "opt/runner-cache",
    "usr/local/bin",
    "usr/local/share/ca-certificates",
    "usr/share/keyrings",
)


class TestDropToolchains(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name) / "a root"
        for name in (*DROPPED, *KEPT):
            (self.root / name).mkdir(parents=True)
        self.bin = Path(scratch.name) / "bin"
        self.bin.mkdir()
        (self.bin / "sudo").symlink_to(Path(__file__).parent / "fixtures/sudo.sh")

    def run_script(self, **env: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["bash", str(SCRIPT), f"{self.root}/"],
            env={"PATH": f"{self.bin}:/usr/bin:/bin", **env},
            capture_output=True,
            text=True,
            check=False,
        )

    def present(self) -> set[str]:
        return {name for name in (*DROPPED, *KEPT) if (self.root / name).exists()}

    def test_a_hosted_runner_loses_the_toolchains_only(self):
        done = self.run_script(RUNNER_ENVIRONMENT="github-hosted")
        self.assertEqual(0, done.returncode, done.stderr)
        self.assertEqual(set(KEPT), self.present())

    def test_any_other_machine_keeps_everything(self):
        for env, code in (
            ({}, 0),
            ({"RUNNER_ENVIRONMENT": "self-hosted"}, 0),
            ({"RUNNER_ENVIRONMENT": "github-hosted", "ACT": "true"}, 1),
        ):
            with self.subTest(env=env):
                self.assertEqual(code, self.run_script(**env).returncode)
                self.assertEqual({*DROPPED, *KEPT}, self.present())


if __name__ == "__main__":
    unittest.main()
