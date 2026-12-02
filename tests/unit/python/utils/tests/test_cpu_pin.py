from __future__ import annotations

import os
import subprocess
import sys
import unittest

from utils.cache.files import PROJECT_ROOT

ALLOWED = len(os.sched_getaffinity(0))


def _pinned(count: int, code: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "utils.tests.cpu_pin",
            str(count),
            sys.executable,
            "-c",
            code,
        ],
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )


class CpuPinTests(unittest.TestCase):
    def test_the_command_sees_only_the_pinned_cpus(self) -> None:
        proc = _pinned(1, "import os; print(len(os.sched_getaffinity(0)))")
        self.assertEqual(proc.stdout.strip(), "1", proc.stderr)

    def test_a_count_above_the_allowed_cpus_keeps_them_all(self) -> None:
        proc = _pinned(ALLOWED + 8, "import os; print(len(os.sched_getaffinity(0)))")
        self.assertEqual(proc.stdout.strip(), str(ALLOWED), proc.stderr)

    def test_the_command_exit_status_is_passed_through(self) -> None:
        self.assertEqual(_pinned(1, "raise SystemExit(3)").returncode, 3)

    def test_importing_the_module_runs_nothing(self) -> None:
        proc = subprocess.run(
            [sys.executable, "-c", "import utils.tests.cpu_pin; print('imported')"],
            cwd=str(PROJECT_ROOT),
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
        self.assertEqual(proc.stdout.strip(), "imported", proc.stderr)
