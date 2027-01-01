# covers: scripts/tests/deploy/ci/report_engine.sh
"""The summary of a deploy job says when the engine in its name scanned nothing."""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text

REPORT = PROJECT_ROOT / "scripts/tests/deploy/ci/report_engine.sh"


class TestReportEngine(unittest.TestCase):
    def report(self, mode: str, engine: str) -> str:
        with tempfile.TemporaryDirectory() as folder:
            summary = Path(folder, "summary")
            summary.touch()
            subprocess.run(
                [str(REPORT), engine],
                check=True,
                env={
                    "PATH": os.environ["PATH"],
                    "INFINITO_DEPLOY_MODE": mode,
                    "GITHUB_STEP_SUMMARY": str(summary),
                },
            )
            return read_text(str(summary))

    def test_a_kubernetes_job_says_that_the_engine_did_not_run(self) -> None:
        said = self.report("kubernetes", "trivy")
        self.assertIn("> [!WARNING]\n", said)
        self.assertIn("`trivy` scanned nothing", said)

    def test_a_job_whose_name_holds_no_wrong_engine_says_nothing(self) -> None:
        for mode, engine in (
            ("swarm", "trivy"),
            ("compose", "grype"),
            ("kubernetes", ""),
        ):
            with self.subTest(mode=mode, engine=engine):
                self.assertEqual("", self.report(mode, engine))

    def test_a_job_that_names_no_mode_stops(self) -> None:
        done = subprocess.run(
            [str(REPORT), "trivy"],
            check=False,
            capture_output=True,
            text=True,
            env={"PATH": os.environ["PATH"], "GITHUB_STEP_SUMMARY": os.devnull},
        )
        self.assertNotEqual(0, done.returncode)
        self.assertIn("INFINITO_DEPLOY_MODE is required", done.stderr)


if __name__ == "__main__":
    unittest.main()
