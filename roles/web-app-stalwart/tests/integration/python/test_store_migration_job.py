from __future__ import annotations

import fcntl
import os
import shlex
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

SCRIPT = (
    PROJECT_ROOT / "roles" / "web-app-stalwart" / "files" / "shell" / "migrate_v016.sh"
)
IMAGE = "stalwartlabs/stalwart-migrate:1.0.0"

STUB_CONTAINER = """#!/bin/sh
printf '%s\\n' "$*" >> "$CALLS"
if [ "$1" = ps ] && [ -f "$PS_OUT" ]; then
  cat "$PS_OUT"
fi
"""


class TestASecondRunStopsAtOnce(unittest.TestCase):
    def setUp(self):
        self.workdir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.workdir)
        self.script = self.workdir / "migrate.sh"
        shutil.copyfile(SCRIPT, self.script)
        values = {
            "IMAGE": IMAGE,
            "NETWORK": "postgres",
            "SOURCE_DIR": str(self.workdir / "source"),
            "TARGET_DIR": str(self.workdir / "target"),
            "STATE_DIR": str(self.workdir / "state"),
            "BACKUP_FILE": str(self.workdir / "backup" / "stalwart-v016.dump"),
            "PG_ADDRESS": "postgres",
            "PG_ADMIN": "postgres",
            "PG_OS_USER": "postgres",
            "DB": "stalwart",
        }
        (self.workdir / "migrate.env").write_text(
            "".join(f"{key}={shlex.quote(value)}\n" for key, value in values.items())
        )
        bindir = self.workdir / "bin"
        bindir.mkdir()
        stub = bindir / "container"
        stub.write_text(STUB_CONTAINER)
        stub.chmod(0o755)
        self.calls = self.workdir / "calls.log"
        self.ps_out = self.workdir / "ps.out"
        self.env = {
            **os.environ,
            "PATH": f"{bindir}{os.pathsep}{os.environ['PATH']}",
            "CALLS": str(self.calls),
            "PS_OUT": str(self.ps_out),
        }

    def _run(self, phase: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["bash", str(self.script), phase],
            env=self.env,
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            check=False,
        )

    def _hold_lock(self):
        handle = (self.workdir / "migrate.lock").open("w")
        self.addCleanup(handle.close)
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def _calls(self) -> list[str]:
        if not self.calls.exists():
            return []
        log = self.calls.read_text()  # nocheck: cache-read  tempdir stub log
        return log.splitlines()

    def test_a_free_lock_lets_the_phase_run(self):
        result = self._run("backup")
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertTrue(any(call.startswith("exec ") for call in self._calls()))

    def test_a_held_lock_stops_the_phase_before_it_touches_anything(self):
        self._hold_lock()
        result = self._run("backup")
        self.assertNotEqual(0, result.returncode)
        self.assertIn("another run holds", result.stderr)
        self.assertEqual([], self._calls())

    def test_a_held_lock_stops_the_whole_run(self):
        self._hold_lock()
        result = self._run("all")
        self.assertNotEqual(0, result.returncode)
        self.assertIn("another run holds", result.stderr)
        self.assertEqual([], self._calls())

    def test_a_container_of_an_earlier_run_stops_the_phase(self):
        self.ps_out.write_text("4f2a9c1d0b7e\n")
        result = self._run("backup")
        self.assertNotEqual(0, result.returncode)
        self.assertIn("still runs", result.stderr)
        self.assertFalse(any(call.startswith("exec ") for call in self._calls()))

    def test_status_reads_the_progress_while_a_run_holds_the_lock(self):
        self._hold_lock()
        result = self._run("status")
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertTrue(any(call.startswith("run ") for call in self._calls()))


if __name__ == "__main__":
    unittest.main()
