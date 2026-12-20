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

SCRIPT = PROJECT_ROOT / "scripts" / "github" / "resolve" / "output_apps.sh"
APPS_STUB = '#!/usr/bin/env bash\nprintf "%s\\n" "${STUB_MATRIX}"\n'
ROWS = [
    {
        "apps": "web-app-cst-landing",
        "variant": "0",
        "label": "🧩 web-app-cst-landing",
    }
]
MASKS = ("landing", "web-app-cst-landing")


class TestOutputApps(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.base = Path(scratch.name)
        self.checkout = self.base / "checkout"
        resolve = self.checkout / "scripts" / "github" / "resolve"
        resolve.mkdir(parents=True)
        shutil.copy(SCRIPT, resolve / SCRIPT.name)
        apps = self.checkout / "scripts" / "meta" / "resolve" / "apps.sh"
        apps.parent.mkdir(parents=True)
        apps.write_text(APPS_STUB, encoding="utf-8")
        apps.chmod(0o755)
        load = self.checkout / "scripts" / "meta" / "env" / "load.sh"
        load.parent.mkdir(parents=True)
        load.write_text('PYTHON="${STUB_PYTHON}"\n', encoding="utf-8")

    def job_output(self, matrix: str, name: str) -> str:
        output = self.base / name
        output.touch()
        done = subprocess.run(
            [
                "bash",
                str(self.checkout / "scripts" / "github" / "resolve" / SCRIPT.name),
            ],
            env={
                "PATH": os.environ["PATH"],
                "PYTHONPATH": str(PROJECT_ROOT),
                "STUB_PYTHON": sys.executable,
                "STUB_MATRIX": matrix,
                "GITHUB_OUTPUT": str(output),
            },
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(0, done.returncode, done.stderr)
        [line] = read_text(str(output)).splitlines()
        return line.removeprefix("apps=")

    def test_the_job_output_carries_the_matrix_but_no_mask(self):
        value = self.job_output(json.dumps(ROWS), "rows")
        self.assertEqual(ROWS, json.loads(value))
        for mask in MASKS:
            self.assertNotIn(mask, value)

    def test_an_empty_matrix_stays_the_list_the_deploy_guard_skips(self):
        self.assertEqual("[]", self.job_output("", "empty"))


if __name__ == "__main__":
    unittest.main()
