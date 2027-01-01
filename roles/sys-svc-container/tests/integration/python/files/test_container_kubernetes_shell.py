# covers: roles/sys-svc-container/files/shell/container_kubernetes.sh
"""The program that ``container exec -e``, ``-u`` and ``-w`` run in a pod."""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT

PROGRAM = PROJECT_ROOT / "roles/sys-svc-container/files/shell/container_kubernetes.sh"
FIXTURES = Path(__file__).parent / "fixtures"


class TestProgram(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.folder = Path(scratch.name)

    def run_it(
        self, *command: str, user: str = "", folder: str = "", data: str = "--\n"
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["sh", str(PROGRAM), user, folder, "web-app-x/app", *command],
            input=data,
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
            env={"PATH": f"{self.folder}:{os.environ['PATH']}"},
        )

    def test_the_lines_before_the_last_one_become_variables(self) -> None:
        done = self.run_it(
            str(FIXTURES / "show.sh"),
            data="ONE=a b\\\\n$HOME\\n--\\nsecond\\n\nTWO=\n--\nrest\n--\n",
        )
        self.assertEqual(
            "a b\\n$HOME\n--\nsecond\n||rest\n--\n", done.stdout, done.stderr
        )

    def test_an_input_that_ends_too_early_runs_nothing(self) -> None:
        for data in ("", "ONE=1\n"):
            with self.subTest(data):
                done = self.run_it("echo", "no", data=data)
                self.assertEqual((126, ""), (done.returncode, done.stdout))
                self.assertIn("the input ended before the variables did", done.stderr)

    def test_an_empty_line_runs_nothing(self) -> None:
        done = self.run_it("echo", "no", data="ONE=1\n\n--\n")
        self.assertNotEqual(0, done.returncode)
        self.assertEqual("", done.stdout)
        self.assertIn("arrived empty on stdin", done.stderr)

    def test_a_folder_that_is_missing_runs_nothing(self) -> None:
        self.assertEqual("/\n", self.run_it("pwd", folder="/").stdout)
        done = self.run_it("echo", "no", folder=str(self.folder / "absent"))
        self.assertEqual((126, ""), (done.returncode, done.stdout))

    def test_a_pod_that_is_no_root_cannot_become_another_user(self) -> None:
        (self.folder / "id").symlink_to(FIXTURES / "id.sh")
        self.assertEqual("ok\n", self.run_it("echo", "ok", user="1000:1000").stdout)
        for user in ("www-data", "0"):
            with self.subTest(user):
                done = self.run_it("echo", "no", user=user)
                self.assertEqual((126, ""), (done.returncode, done.stdout))
                self.assertIn("web-app-x/app runs as user 1000", done.stderr)


if __name__ == "__main__":
    unittest.main()
