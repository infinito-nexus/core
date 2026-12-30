# covers: cli/meta/ci/tested_tree/__main__.py cli/meta/ci/tested_tree/look_up.py cli/meta/ci/tested_tree/rules.py
from __future__ import annotations

import contextlib
import io
import subprocess
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from cli.meta.ci.tested_tree import __main__ as command
from cli.meta.ci.tested_tree.look_up import GreenRun
from cli.meta.ci.tested_tree.rules import RefusedError
from tests.unit.python.cli.meta.ci.tested_tree._github import DIGESTS, PULL, PUSH, RUN

ARGUMENTS = [
    "--repository",
    PUSH.repository,
    "--before",
    PUSH.before,
    "--commit",
    PUSH.commit,
    "--images",
    PUSH.images,
    "--distros",
    *PUSH.distros,
]
URL = f"https://github.com/acme/core/actions/runs/{RUN}"


class TestCommand(unittest.TestCase):
    def _run(self, outcome: object) -> dict[str, str]:
        """Args:
            outcome: what the look-up returns, or the exception it raises.

        Returns:
            The outputs of the step.
        """
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "output"
            output.touch()
            with (
                unittest.mock.patch.dict(
                    command.os.environ, {"GITHUB_OUTPUT": str(output)}
                ),
                unittest.mock.patch.object(
                    command, "look_up", side_effect=[outcome]
                ) as look_up,
                contextlib.redirect_stdout(io.StringIO()),
            ):
                self.assertEqual(command.main(ARGUMENTS), 0)
            self.assertEqual(look_up.call_args.args[2], PUSH)
            text = output.read_text()  # nocheck: cache-read  tempdir step output
        return dict(line.split("=", 1) for line in text.splitlines())

    def test_a_find_hands_over_the_run_and_every_digest(self) -> None:
        outputs = self._run(GreenRun(URL, PULL, DIGESTS))
        images = dict(entry.split("@") for entry in outputs.pop("images").split())
        self.assertEqual(images, DIGESTS)
        self.assertEqual(outputs, {"run": URL, "pull": str(PULL)})

    def test_every_other_outcome_hands_over_the_reason_alone(self) -> None:
        for outcome, reason in (
            (RefusedError("the result is older than one day"), "older than one day"),
            (subprocess.CalledProcessError(1, "gh"), "CalledProcessError"),
            (subprocess.TimeoutExpired("gh", 120), "TimeoutExpired"),
            (FileNotFoundError("gh"), "FileNotFoundError"),
            (KeyError("tree"), "KeyError"),
            (ValueError("no JSON"), "ValueError"),
            (TypeError("None"), "TypeError"),
        ):
            with self.subTest(outcome=outcome):
                outputs = self._run(outcome)
                self.assertEqual(list(outputs), ["reason"])
                self.assertIn(reason, outputs["reason"])

    def test_a_job_name_with_a_line_break_adds_no_output(self) -> None:
        outputs = self._run(RefusedError(f"the job 'x\nrun={URL}\nimages=a@b' is red"))
        self.assertEqual(list(outputs), ["reason"])


if __name__ == "__main__":
    unittest.main()
