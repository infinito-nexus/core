# covers: scripts/tests/deploy/ci/dedicated.sh scripts/tests/deploy/utils/wazuh/record.sh
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT

COMMAND = (
    PROJECT_ROOT
    / "tests/integration/scripts/tests/deploy/fixtures/dedicated/command.sh"
)
COMMANDS = ("docker", "sudo", "df", "python3")
SCRIPTS = Path("scripts/tests/deploy")
APP, BESIDE = "web-app-gitea", "web-app-wazuh"
RECORDER = "utils.tests.wazuh.record"


class TestADeployOfTheCi(unittest.TestCase):
    """The script runs in a copy of its folder with commands that only report."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.distro = self.root.name
        reports = Path("/tmp/playwright-artifacts") / self.distro
        self.addCleanup(shutil.rmtree, reports, ignore_errors=True)
        shutil.copytree(PROJECT_ROOT / SCRIPTS, self.root / SCRIPTS)
        (self.root / ".env").write_text(
            "INFINITO_PLAYWRIGHT_REPORTS_BASE_DIR=/reports\n"
            "INFINITO_RESCUE_DIAGNOSTICS_DIR=/diagnostics\n"
            f"INFINITO_RESCUE_DIAGNOSTICS_BASE={self.root}/rescue\n"
            "INFINITO_DNS53_SAMPLER_LOG=/sampler.log\n"
            "INFINITO_SRC_DIR=/src\n"
        )
        self.commands = self.root / "bin"
        self.commands.mkdir()
        for name in COMMANDS:
            shutil.copy(COMMAND, self.commands / name)
            (self.commands / name).chmod(0o755)
        self.log = self.root / "commands.log"

    def deploy(self, *, beside: str = "", fails: str = "no such call") -> tuple:
        """
        Args:
            beside: the applications to install beside the one under test.
            fails: the call that fails.

        Returns:
            The exit code and the calls, one per line.
        """
        done = subprocess.run(
            ["bash", str(self.root / SCRIPTS / "ci/dedicated.sh"), "--apps", APP],
            env={
                "PATH": f"{self.commands}:{os.environ['PATH']}",
                "PYTHON": "python3",
                "COMMAND_LOG": str(self.log),
                "COMMAND_FAILS": fails,
                "INFINITO_CONTAINER": "host",
                "INFINITO_DISTRO": self.distro,
                "INFINITO_INVENTORY_DIR": str(self.root / "inventories/one"),
                "INFINITO_DOCKER_VOLUME": str(self.root / "docker"),
                "INFINITO_PRESERVE_DOCKER_CACHE": "true",
                "INFINITO_TIMEOUT_MULTIPLIER": "1",
                "DEPLOY_BESIDE": beside,
                "INFINITO_MIGRATION_BASELINE": "",
            },
            capture_output=True,
            text=True,
            check=False,
        )
        with self.log.open(encoding="utf-8") as held:
            return done.returncode, held.read().splitlines()

    @staticmethod
    def call(calls: list[str], name: str) -> str:
        (found,) = (one for one in calls if name in one)
        return found

    def test_a_deploy_ends_with_the_lines_of_its_applications(self) -> None:
        code, calls = self.deploy()
        self.assertEqual(0, code)
        recorded = self.call(calls, RECORDER)
        self.assertIn(f"--apps {APP} --source /src", recorded)
        self.assertTrue(recorded.endswith(" host"))
        deployed = self.call(calls, "development deploy")
        self.assertLess(calls.index(deployed), calls.index(recorded))
        stopped = self.call(calls, "development down")
        self.assertLess(calls.index(recorded), calls.index(stopped))

    def test_what_stands_beside_is_installed_and_recorded_with_it(self) -> None:
        _, calls = self.deploy(beside=BESIDE)
        for name in ("development init", "development deploy", RECORDER):
            with self.subTest(name=name):
                self.assertIn(f"--apps {APP} {BESIDE} ", self.call(calls, name))

    def test_a_deploy_whose_monitoring_saw_nothing_is_red(self) -> None:
        code, calls = self.deploy(beside=BESIDE, fails=RECORDER)
        self.assertNotEqual(0, code)
        self.call(calls, "development down")


if __name__ == "__main__":
    unittest.main()
