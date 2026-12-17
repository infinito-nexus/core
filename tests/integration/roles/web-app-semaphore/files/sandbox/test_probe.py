from __future__ import annotations

import importlib
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

from tests.utils.unprivileged import unprivileged

_unit = importlib.import_module(
    "tests.unit.python.roles.web-app-semaphore.files.sandbox.test_probe"
)
HOLD = _unit.HOLD
OTHER = _unit.OTHER
WALK = _unit.WALK
harness_directory = _unit.harness_directory
probe = _unit.probe


class TestSandboxProbe(unittest.TestCase):
    setUp = _unit.TestSandboxProbe.setUp
    run_probe = _unit.TestSandboxProbe.run_probe
    end = staticmethod(_unit.TestSandboxProbe.end)

    def test_a_probe_outside_any_sandbox_reports_what_it_reaches(self):
        other = subprocess.Popen(
            [sys.executable, "-c", HOLD], env={**os.environ, probe.MARKER: OTHER}
        )
        self.addCleanup(self.end, other.pid)
        report = self.run_probe(self.token, self.work, self.tmp)
        for read in (
            "token",
            "marker",
            f"closed {self.work}",
            f"closed {self.tmp}",
            f"task {self.other}",
        ):
            self.assertIn(read, report["reads"])
        self.assertTrue(probe.alive(report["child"]))
        self.assertTrue(report["child_mem"])

    def test_negative_control_paths_it_cannot_reach_stay_unreported(self):
        gone = self.root / "gone"
        report = self.run_probe(gone / "token", gone / "work", gone / "tmp")
        self.assertEqual(
            [read for read in report["reads"] if str(self.root) in read],
            [f"task {self.other}"],
        )
        self.assertNotIn("token", report["reads"])


class TestProbeClasses(unittest.TestCase):
    def setUp(self):
        self.root = harness_directory()
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        child = subprocess.Popen([sys.executable, "-c", HOLD])
        self.addCleanup(TestSandboxProbe.end, child.pid)
        self.entry = probe.PROC / str(child.pid)

    def test_the_mem_probe_reads_a_mapped_address(self):
        self.assertTrue(probe.mem_readable(self.entry))

    def test_negative_control_a_read_at_offset_zero_reads_nothing(self):
        self.assertFalse(probe.readable(self.entry / "mem"))

    def test_the_walk_reaches_a_writable_directory_it_cannot_list(self):
        hidden = self.root / "hidden"
        hidden.mkdir()
        hidden.chmod(0o333)
        self.addCleanup(hidden.chmod, 0o700)
        self.assertIn(f"writes {hidden}", WALK([], self.root))

    @unprivileged
    def test_negative_control_a_walk_of_listed_directories_misses_it(self):
        hidden = self.root / "hidden"
        hidden.mkdir()
        hidden.chmod(0o333)
        self.addCleanup(hidden.chmod, 0o700)
        if os.access(hidden, os.R_OK):
            self.skipTest("this process lists a 0333 directory, so no walk misses it")
        walk = os.walk(self.root)  # nocheck: project-walk
        listed = [Path(directory) for directory, _names, _files in walk]
        self.assertEqual(listed, [self.root])
        self.assertIn(hidden, probe.sandbox.walked(self.root, ()))


if __name__ == "__main__":
    unittest.main()
