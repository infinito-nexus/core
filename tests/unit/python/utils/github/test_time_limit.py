# covers: .github/workflows/**
from __future__ import annotations

import contextlib
import io
import os
import tempfile
import unittest
import unittest.mock as mock
from pathlib import Path

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.github import time_limit

NOW = 1_800_000_000
WORKFLOW = """name: "Example"

on:
  workflow_call:

jobs:
  first:
    runs-on: ubuntu-26.04
    steps:
      - name: A step with a limit of its own
        timeout-minutes: 5
        run: make first

  second:
    runs-on: ubuntu-26.04
    timeout-minutes: 60
    steps:
      - run: make second
"""


class TestTheLimitOfAJob(unittest.TestCase):
    def test_every_limit_of_every_workflow_is_read_like_a_yaml_parser_reads_it(self):
        compared = 0
        for path in sorted(time_limit.WORKFLOWS.glob("*.yml")):
            for job, declared in load_yaml_any(str(path))["jobs"].items():
                if "timeout-minutes" not in declared:
                    continue
                compared += 1
                with self.subTest(workflow=path.name, job=job):
                    self.assertEqual(
                        declared["timeout-minutes"],
                        time_limit.limit_minutes(read_text(str(path)), job),
                    )
        self.assertGreater(compared, 10)

    def test_the_limit_of_a_step_or_of_the_next_job_is_not_that_of_the_job(self):
        with self.assertRaisesRegex(ValueError, "'first' has no timeout-minutes"):
            time_limit.limit_minutes(WORKFLOW, "first")


class TestTheWarning(unittest.TestCase):
    def _run(self, minutes: float) -> tuple[str, str]:
        """Args:
            minutes: how long the job ``second`` has run. The runner creates the
                folder of the event once and writes the event before every step.

        Returns:
            What the module wrote to the log and to the job summary.
        """
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (base / "example.yml").write_text(WORKFLOW, encoding="utf-8")
        event, summary = base / "_github_workflow/event.json", base / "summary.md"
        event.parent.mkdir()
        event.write_text("{}", encoding="utf-8")
        os.utime(event.parent, (NOW, NOW))
        last_step = NOW + 60 * minutes
        event.write_text("{}", encoding="utf-8")
        os.utime(event, (last_step, last_step))
        summary.write_text("what an earlier step wrote\n", encoding="utf-8")
        environment = {
            "GITHUB_ACTIONS": "true",
            "GITHUB_JOB": "second",
            "GITHUB_EVENT_PATH": str(event),
            "GITHUB_STEP_SUMMARY": str(summary),
        }
        log = io.StringIO()
        with (
            mock.patch.dict(os.environ, environment),
            mock.patch.object(time_limit, "WORKFLOWS", base),
            mock.patch.object(time_limit.sys, "argv", ["time_limit", "example.yml"]),
            mock.patch.object(time_limit.time, "time", return_value=last_step),
            contextlib.redirect_stdout(log),
        ):
            time_limit.main()
        return log.getvalue(), read_text(str(summary))

    def test_a_job_above_the_share_warns_in_the_log_and_in_the_summary(self):
        log, summary = self._run(48)
        self.assertTrue(log.startswith("::warning title=Time limit::"), log)
        self.assertIn("The job second has used 48 of its 60 minutes (80%).", log)
        kept, _, added = summary.partition("\n")
        self.assertEqual("what an earlier step wrote", kept)
        self.assertTrue(added.startswith("> [!WARNING]\n> The job second"), added)

    def test_a_job_at_the_share_stays_silent(self):
        self.assertEqual(("", "what an earlier step wrote\n"), self._run(42))


if __name__ == "__main__":
    unittest.main()
