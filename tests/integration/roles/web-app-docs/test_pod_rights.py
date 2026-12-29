# covers: roles/web-app-docs/meta/services.yml cli/build/docs/readme/** tests/integration/infrastructure/kubernetes/_render.py

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path, PurePosixPath

from tests.integration.infrastructure.kubernetes._render import render
from utils import PROJECT_ROOT

ROLE = "web-app-docs"
OVERVIEW = "cli.build.docs.readme.overview"


class TestPodRights(unittest.TestCase):
    def test_the_overview_writes_into_its_home_only_where_the_pod_may(self) -> None:
        rights = render((ROLE, 0))[2]["rights"]["docs"]
        with tempfile.TemporaryDirectory() as scratch:
            home, readme = Path(scratch, "home"), Path(scratch, "README.md")
            home.mkdir()
            shutil.copy(PROJECT_ROOT / "README.md", readme)
            command = [sys.executable, "-P", "-m", OVERVIEW, "--readme", str(readme)]
            subprocess.run(
                [*command, "--roles-dir", str(PROJECT_ROOT / "roles")],
                env={
                    "HOME": str(home),
                    "PATH": os.environ["PATH"],
                    "PYTHONPATH": str(PROJECT_ROOT),
                },
                check=True,
                capture_output=True,
            )
            written = [PurePosixPath("/", path.name) for path in home.iterdir()]
        refused = [
            str(path)
            for path in written
            if not any(path.is_relative_to(folder) for folder in rights.writable)
        ]
        self.assertTrue(written)
        self.assertEqual([], refused)


if __name__ == "__main__":
    unittest.main()
