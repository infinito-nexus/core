# covers: roles/sys-svc-engine/files/python/infinito_elector/pulse.py
from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from utils import PROJECT_ROOT

PROGRAMS = PROJECT_ROOT / "roles/sys-svc-engine/files/python"

_spec = importlib.util.spec_from_file_location(
    "elector_pulse", PROGRAMS / "infinito_elector/pulse.py"
)
pulse = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pulse)


class TestPulse(unittest.TestCase):
    def asked(self, place: str) -> int:
        """
        Args:
            place: the file the election leaves its sign in.
        """
        done = subprocess.run(
            [sys.executable, "-m", "infinito_elector.pulse"],
            env={**os.environ, "PYTHONPATH": str(PROGRAMS), pulse.VARIABLE: place},
            timeout=30,
            check=False,
        )
        return done.returncode

    def test_the_cluster_gets_the_answer_as_an_exit_code(self) -> None:
        now = time.clock_gettime(time.CLOCK_BOOTTIME)
        first = pulse.container_started() + 1
        with tempfile.TemporaryDirectory() as folder:
            place = Path(folder) / "pulse"
            self.assertEqual(0, self.asked(str(place)))
            place.write_text(str(now))
            self.assertEqual(0, self.asked(str(place)))
            place.write_text(str(first))
            is_frozen = now - first >= pulse.FROZEN_SECONDS
            self.assertEqual(int(is_frozen), self.asked(str(place)))
            self.assertEqual(0, self.asked(""))


if __name__ == "__main__":
    unittest.main()
