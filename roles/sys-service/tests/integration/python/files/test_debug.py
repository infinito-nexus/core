from __future__ import annotations

import os
import shlex
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/sys-service/files/shell/debug.sh"
STUB = Path(__file__).parent / "fixtures" / "log_call.sh"
UNIT = r"backup@mnt-disk\x2d1.service"


class TestServiceDebug(unittest.TestCase):
    def report(
        self, *, main_pid: str, failing: str, **env: str
    ) -> tuple[subprocess.CompletedProcess[str], list[list[str]]]:
        """
        Args:
            main_pid: the ExecMainPID systemctl reports.
            failing: regular expression of the calls that fail; empty for none.
            env: the SYSTEM_SERVICE_DEBUG_* variables of the run.

        Returns:
            The finished process and the arguments of every logged call.
        """
        with tempfile.TemporaryDirectory() as tmp:
            bin_dir = Path(tmp) / "bin"
            bin_dir.mkdir()
            for name in ("journalctl", "ps", "systemctl"):
                (bin_dir / name).symlink_to(STUB)
            log = Path(tmp) / "calls.log"
            log.touch()
            done = subprocess.run(
                ["sh", str(SCRIPT)],
                env={
                    "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
                    "STUB_FAILING": failing,
                    "STUB_LOG": str(log),
                    "STUB_MAIN_PID": main_pid,
                    **env,
                },
                capture_output=True,
                text=True,
                check=False,
            )
            calls = log.read_text()  # nocheck: cache-read tempdir
        return done, [shlex.split(call) for call in calls.splitlines()]

    def test_a_missing_unit_is_refused_before_anything_is_asked(self) -> None:
        done, calls = self.report(main_pid="", failing="")
        self.assertNotEqual(done.returncode, 0, "no unit passes as a report")
        self.assertIn("SYSTEM_SERVICE_DEBUG_UNIT", done.stderr)
        self.assertEqual(calls, [])

    def test_a_failing_query_is_noted_and_the_later_ones_still_run(self) -> None:
        done, calls = self.report(
            SYSTEM_SERVICE_DEBUG_UNIT=UNIT, failing=" status ", main_pid=""
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("rc=1", done.stdout)
        words = {word for call in calls for word in call}
        self.assertLessEqual({"cat", "journalctl"}, words)

    def test_an_escaped_unit_name_reaches_every_query_unchanged(self) -> None:
        _, calls = self.report(SYSTEM_SERVICE_DEBUG_UNIT=UNIT, main_pid="", failing="")
        self.assertTrue(calls)
        for call in calls:
            with self.subTest(call=call):
                self.assertIn(UNIT, call)

    def test_the_main_process_of_the_unit_is_shown(self) -> None:
        _, calls = self.report(
            SYSTEM_SERVICE_DEBUG_UNIT=UNIT, main_pid="4711", failing=""
        )
        self.assertIn("4711", [call[-1] for call in calls if call[0] == "ps"])

    def test_a_unit_without_a_main_process_asks_for_none(self) -> None:
        for main_pid in ("", "0", "[not set]"):
            with self.subTest(main_pid=main_pid):
                done, calls = self.report(
                    SYSTEM_SERVICE_DEBUG_UNIT=UNIT, main_pid=main_pid, failing=""
                )
                self.assertNotIn("ps", [call[0] for call in calls])
                self.assertEqual(done.returncode, 0, done.stderr)

    def test_the_context_is_printed_as_it_is(self) -> None:
        context = 'disk 100% full, $HOME and `id`\n\\tpath "C:\\new"'
        done, _ = self.report(
            SYSTEM_SERVICE_DEBUG_UNIT=UNIT,
            SYSTEM_SERVICE_DEBUG_CONTEXT=context,
            main_pid="",
            failing="",
        )
        self.assertIn(context, done.stdout)

    def test_the_journal_shows_the_number_of_lines_that_was_asked_for(self) -> None:
        _, calls = self.report(
            SYSTEM_SERVICE_DEBUG_UNIT=UNIT,
            SYSTEM_SERVICE_DEBUG_JOURNAL_LINES="37",
            main_pid="",
            failing="",
        )
        journal = next(call for call in calls if call[0] == "journalctl")
        self.assertEqual(journal[journal.index("-n") + 1], "37")


if __name__ == "__main__":
    unittest.main()
