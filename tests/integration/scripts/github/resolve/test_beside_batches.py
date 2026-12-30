# covers: scripts/github/resolve/beside_batches.sh cli/meta/ci/custom_roles/**
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text

SCRIPT = PROJECT_ROOT / "scripts" / "github" / "resolve" / "beside_batches.sh"
FIXTURES = Path(__file__).parent / "fixtures"
PYTHON_STUB = FIXTURES / "matrix_python.sh"
BATCHES = [{"index": "1", "name": "1️⃣ Batch ⭐", "marker": " ⭐"}]
FLAGS = {
    "--beside": ("INPUT_RESUME", "1"),
    "--queue-rows": ("INPUT_QUEUE_ROWS", "true"),
    "--sweep": ("INFINITO_CI_SWEEP", "7"),
    "--whitelist": ("INFINITO_WHITELIST", "web-app-a web-app-b"),
    "--priority": ("INPUT_PRIORITY", "web-app-a"),
    "--modes": ("INPUT_MODE", "compose swarm"),
    "--network": ("INPUT_NETWORK", "tor"),
    "--vpn": ("INPUT_VPN", "enforced"),
    "--migration": ("INPUT_MIGRATION", "enabled"),
    "--distros": ("INPUT_DISTROS", "arch debian"),
    "--filesystem": ("INPUT_FILESYSTEM", "zfs"),
    "--architectures": ("INPUT_ARCHITECTURES", "arm64"),
    "--lifecycles": ("INPUT_LIFECYCLES", "stable"),
}


class TestBesideBatches(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.base = Path(scratch.name)
        load = self.base / "scripts" / "meta" / "env" / "load.sh"
        load.parent.mkdir(parents=True)
        shutil.copy(FIXTURES / "load.sh", load)
        self.arguments = self.base / "arguments"
        self.output = self.base / "output"
        self.output.touch()

    def _run(self, **changed: str) -> subprocess.CompletedProcess[str]:
        env = {
            "PATH": os.environ["PATH"],
            "PYTHONPATH": str(PROJECT_ROOT),
            "STUB_PYTHON": str(PYTHON_STUB),
            "REAL_PYTHON": sys.executable,
            "STUB_ARGUMENTS": str(self.arguments),
            "STUB_BATCHES": json.dumps(BATCHES),
            "GITHUB_OUTPUT": str(self.output),
            **dict(FLAGS.values()),
            **changed,
        }
        return subprocess.run(
            ["bash", str(SCRIPT)],
            cwd=self.base,
            env={name: value for name, value in env.items() if value != "unset"},
            capture_output=True,
            text=True,
            check=False,
        )

    def test_every_axis_of_the_run_reaches_the_planner(self) -> None:
        done = self._run()
        self.assertEqual(0, done.returncode, done.stderr)
        handed = read_text(str(self.arguments)).splitlines()
        self.assertEqual(
            dict(zip(handed[::2], handed[1::2], strict=True)),
            {flag: value for flag, (_, value) in FLAGS.items()},
        )

    def test_the_job_output_carries_the_batches_but_no_readable_text(self) -> None:
        self.assertEqual(0, self._run().returncode)
        [line] = read_text(str(self.output)).splitlines()
        name, value = line.split("=", 1)
        self.assertEqual((name, json.loads(value)), ("batches", BATCHES))
        self.assertNotIn("Batch", value)

    def test_no_batch_stays_the_list_the_serial_chain_asks_for(self) -> None:
        self.assertEqual(0, self._run(STUB_BATCHES="[]").returncode)
        self.assertEqual(read_text(str(self.output)), "batches=[]\n")

    def test_a_failed_planner_or_a_missing_input_writes_no_output(self) -> None:
        missing = {name: "unset" for name, _ in FLAGS.values()}
        for changed in (
            {"STUB_BATCHES": "unset"},
            *({k: v} for k, v in missing.items()),
        ):
            with self.subTest(changed=changed):
                self.assertNotEqual(0, self._run(**changed).returncode)
                self.assertEqual(read_text(str(self.output)), "")


if __name__ == "__main__":
    unittest.main()
