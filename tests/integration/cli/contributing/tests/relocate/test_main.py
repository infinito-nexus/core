# nocheck: test-layout -- fixtures spell old test locations on purpose
from __future__ import annotations

import contextlib
import io
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from cli.contributing.tests.relocate import __main__ as relocate
from cli.contributing.tests.relocate.plan import CollisionError
from tests.integration.cli.contributing.changelog.extract._repo import FixtureRepo
from utils.cache import files

ROLE = "web-app-demo"
OLD = f"tests/integration/roles/{ROLE}/test_a.py"
NEW = f"roles/{ROLE}/tests/integration/python/test_a.py"


class TestRelocate(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        environ = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        for patcher in (
            patch.dict(os.environ, environ, clear=True),
            patch.object(relocate, "PROJECT_ROOT", self.root),
            patch.object(files, "PROJECT_ROOT", self.root),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.addCleanup(files._reset)
        self.repo = FixtureRepo(self.root)
        self.repo.write(f"roles/{ROLE}/README.md", "demo\n")
        self.repo.write(OLD, "ROOT = Path(__file__).resolve().parents[4]\n")
        self.repo.write("Makefile", f"demo:\n\tpytest {OLD}\n")

    def _run(self, *argv: str) -> str:
        files._reset()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(relocate.main(list(argv)), 0)
        return out.getvalue()

    def _apply(self) -> str:
        return self._run("--apply")

    def _text(self, rel: str) -> str:
        path = self.root / rel
        return path.read_text(encoding="utf-8")  # nocheck: cache-read tempdir

    def test_a_tracked_test_moves_with_its_history_and_its_references(self) -> None:
        self.repo.commit("old layout")
        out = self._apply()
        self.assertEqual(
            self.repo.git("diff", "--cached", "--name-status", "-M").split(),
            ["R100", OLD, NEW],
        )
        self.assertEqual(
            self._text(NEW), "ROOT = Path(__file__).resolve().parents[5]\n"
        )
        self.assertEqual(self._text("Makefile"), f"demo:\n\tpytest {NEW}\n")
        self.assertFalse((self.root / "tests").exists())
        for line in (f"{OLD} -> {NEW}", "edited Makefile", f"edited {NEW}"):
            self.assertIn(line, out.splitlines())

    def test_a_test_git_does_not_track_moves_too(self) -> None:
        self._apply()
        self.assertEqual(
            self._text(NEW), "ROOT = Path(__file__).resolve().parents[5]\n"
        )
        self.assertFalse((self.root / OLD).exists())

    def test_the_plan_names_a_file_that_only_mentions_an_old_directory(self) -> None:
        self._apply()
        stale = f"demo:\n\tpytest {OLD}\n"
        self.repo.write("Makefile", stale)
        self.assertEqual(
            self._run().splitlines(),
            [
                "names an old directory: Makefile",
                "0 files to move, 1 files name an old directory",
            ],
        )
        self.assertEqual(self._text("Makefile"), stale)

    def test_a_taken_target_keeps_every_file(self) -> None:
        self.repo.commit("old layout")
        self.repo.write(NEW, "mine\n")
        with self.assertRaises(CollisionError):
            self._apply()
        self.assertEqual(self._text(NEW), "mine\n")
        self.assertTrue((self.root / OLD).exists())

    def test_a_run_that_stopped_halfway_is_finished_by_the_next(self) -> None:
        self.repo.write(OLD.replace("_a", "_b"), self._text(OLD))
        self.repo.commit("old layout")
        with (
            patch.object(relocate, "_edit", side_effect=PermissionError),
            self.assertRaises(PermissionError),
        ):
            self._apply()
        self._apply()
        self.assertEqual(
            self._text(NEW.replace("_a", "_b")),
            "ROOT = Path(__file__).resolve().parents[5]\n",
        )
        self.assertEqual(self._text("Makefile"), f"demo:\n\tpytest {NEW}\n")

    def test_an_open_merge_conflict_stops_it_before_the_first_move(self) -> None:
        self.repo.commit("old layout")
        self.repo.git("checkout", "-q", "-b", "other")
        self.repo.write("Makefile", "theirs:\n")
        self.repo.commit("theirs")
        self.repo.git("checkout", "-q", "main")
        self.repo.write("Makefile", "ours:\n")
        self.repo.commit("ours")
        with self.assertRaises(subprocess.CalledProcessError):
            self.repo.git("merge", "other")
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            self._apply()
        self.assertTrue((self.root / OLD).exists())


if __name__ == "__main__":
    unittest.main()
