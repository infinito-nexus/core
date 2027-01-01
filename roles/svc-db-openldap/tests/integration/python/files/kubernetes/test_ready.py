# covers: roles/sys-svc-engine/files/python/infinito_elector/pulse.py roles/svc-db-openldap/files/shell/kubernetes/ready.sh roles/svc-db-openldap/files/shell/kubernetes/alive.sh roles/svc-db-openldap/files/shell/kubernetes/common.sh roles/svc-db-openldap/tests/integration/python/files/kubernetes/fixtures/serving/**
from __future__ import annotations

import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from utils import PROJECT_ROOT

SCRIPTS = PROJECT_ROOT / "roles/svc-db-openldap/files/shell/kubernetes"
STAND_IN = Path(__file__).parent / "fixtures/serving"
ELECTOR = PROJECT_ROOT / "roles/sys-svc-engine/files/python"
GENERATION = "0123456789abcdef"
SOCKET, NETWORK = "ldapi:///", "ldap://10.0.0.1:1389/"


class TestProbes(unittest.TestCase):
    def _holds(
        self, probe: str, served: str, *, opened: bool, held: str, frozen: bool = False
    ) -> bool:
        """
        Args:
            probe: the program the cluster asks.
            served: the address the server answers on, empty for none.
            opened: whether the instance has opened its directory.
            held: the name of the directory, empty before there is one.
            frozen: whether the program that picks the writer stands still.

        Returns:
            What the program says about the instance.
        """
        with tempfile.TemporaryDirectory() as folder:
            if opened:
                Path(folder, "open").touch()
            sign = Path(folder, "pulse")
            now = time.clock_gettime(time.CLOCK_BOOTTIME)
            sign.write_text(str(now - 60 * frozen))
            done = subprocess.run(
                ["/bin/bash", str(SCRIPTS / probe)],
                env={
                    "PATH": f"{STAND_IN}:{os.environ['PATH']}",
                    "SCRIPTS": str(SCRIPTS),
                    "SERVED": served,
                    "RUN_FOLDER": folder,
                    "DATA_FOLDER": folder,
                    "GENERATION": held,
                    "INSTANCES": "10.0.0.1 10.0.0.2 10.0.0.3",
                    "OWN_ADDRESS": "10.0.0.1",
                    "ORDINAL": "0",
                    "INSTANCE_PORT": "1389",
                    "ANSWER_SECONDS": "5",
                    "PYTHONPATH": str(ELECTOR),
                    "ELECTOR_PULSE_FILE": str(sign),
                },
                stderr=subprocess.PIPE,
                text=True,
                timeout=30,
                check=False,
            )
        self.assertEqual("", done.stderr)
        return done.returncode == 0

    def test_an_instance_is_ready_once_the_others_reach_its_open_directory(
        self,
    ) -> None:
        for served, opened, held, ready in (
            ("", False, "", True),
            (NETWORK, False, GENERATION, False),
            (SOCKET, True, GENERATION, False),
            (NETWORK, True, GENERATION, True),
        ):
            with self.subTest(served=served, opened=opened, held=held):
                self.assertIs(
                    ready, self._holds("ready.sh", served, opened=opened, held=held)
                )

    def test_a_frozen_election_beside_a_server_that_answers_starts_again(self) -> None:
        for opened, alive in ((True, False), (False, True)):
            with self.subTest(opened=opened):
                said = self._holds(
                    "alive.sh", SOCKET, opened=opened, held=GENERATION, frozen=True
                )
                self.assertIs(alive, said)

    def test_only_a_server_that_opened_and_went_silent_starts_again(self) -> None:
        for served, opened, alive in (
            ("", False, True),
            ("", True, False),
            (SOCKET, True, True),
        ):
            with self.subTest(served=served, opened=opened):
                self.assertIs(
                    alive,
                    self._holds("alive.sh", served, opened=opened, held=GENERATION),
                )


if __name__ == "__main__":
    unittest.main()
