# covers: roles/web-app-hermes/files/shell/start-in-pod.sh
from __future__ import annotations

import os
import signal
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT
from utils.cache.files import read_text

START = PROJECT_ROOT / "roles/web-app-hermes/files/shell/start-in-pod.sh"
STEP = Path(__file__).with_name("fixtures") / "step.sh"
WAIT_SECONDS = 20


class TestStartInPod(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.seed = self.root / "seed.yaml"
        self.target = self.root / "config.yaml"
        self.seed.write_text("from: deploy\n")
        for name in ("prepare", "webui", "main"):
            (self.root / name).symlink_to(STEP)

    def start(self, *arguments: str, **environment: str) -> subprocess.Popen[str]:
        """
        Args:
            arguments: what follows the start of the image.
            environment: what the pod gives the program beside its paths.

        Returns:
            The running program; each step of it writes its name into ``ran``.
        """
        return subprocess.Popen(
            [
                "bash",
                str(START),
                *(str(self.root / name) for name in ("prepare", "webui", "main")),
                *arguments,
            ],
            env={
                "PATH": os.environ["PATH"],
                "RAN": str(self.root / "ran"),
                "HERMES_CONFIG_SEED": str(self.seed),
                "HERMES_CONFIG_TARGET": str(self.target),
                "PREPARE_ENDS": "0",
                "WEBUI_ENDS": "stays",
                "MAIN_ENDS": "0",
                "MAIN_FOLLOWS": "",
                **environment,
            },
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )

    def ran(self) -> list[str]:
        """
        Returns:
            What the steps wrote, in the order in which they started.
        """
        return read_text(str(self.root / "ran")).splitlines()

    def test_the_gateway_starts_on_the_config_of_the_deploy(self) -> None:
        self.target.write_text("from: dashboard\n")
        started = self.start("gateway")
        self.assertEqual(0, started.wait(WAIT_SECONDS), started.communicate()[0])
        self.assertEqual("from: deploy\n", read_text(str(self.target)))
        self.assertEqual(["prepare", "main gateway"], self.ran())

    def test_a_pod_whose_gateway_ends_ends_with_it(self) -> None:
        started = self.start(
            "gateway", HERMES_DASHBOARD="1", MAIN_ENDS="7", MAIN_FOLLOWS="webui"
        )
        self.assertEqual(7, started.wait(WAIT_SECONDS), started.communicate()[0])
        self.assertIn("webui", self.ran())

    def test_a_pod_whose_web_page_ends_ends_with_it(self) -> None:
        started = self.start(
            "gateway", HERMES_DASHBOARD="1", MAIN_ENDS="stays", WEBUI_ENDS="3"
        )
        self.assertEqual(3, started.wait(WAIT_SECONDS), started.communicate()[0])

    def test_nothing_starts_when_the_preparation_fails(self) -> None:
        started = self.start("gateway", PREPARE_ENDS="5")
        self.assertEqual(5, started.wait(WAIT_SECONDS), started.communicate()[0])
        self.assertEqual(["prepare"], self.ran())

    def test_a_stop_reaches_both(self) -> None:
        started = self.start(
            "gateway", HERMES_DASHBOARD="1", MAIN_ENDS="stays", WEBUI_ENDS="stays"
        )
        waiting = {started.stdout.readline().strip() for _ in range(2)}
        self.assertEqual({"main waits", "webui waits"}, waiting)
        started.send_signal(signal.SIGTERM)
        started.communicate(timeout=WAIT_SECONDS)
        self.assertNotEqual(0, started.returncode)
        self.assertEqual({"main stopped", "webui stopped"}, {*self.ran()[-2:]})


if __name__ == "__main__":
    unittest.main()
