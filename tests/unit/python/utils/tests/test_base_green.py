# covers: utils/tests/base_green.py
import os
import tempfile
import unittest.mock
from pathlib import Path

from utils.tests import base_green

GREEN_RUN = {"status": "completed", "conclusion": "success"}


class VerdictTest(unittest.TestCase):
    def test_all_completed_green_or_skipped_is_green(self):
        runs = [GREEN_RUN, {"status": "completed", "conclusion": "skipped"}]
        self.assertTrue(base_green.verdict(runs))

    def test_one_failed_run_is_red(self):
        runs = [GREEN_RUN, {"status": "completed", "conclusion": "failure"}]
        self.assertFalse(base_green.verdict(runs))

    def test_cancelled_run_is_red(self):
        self.assertFalse(
            base_green.verdict([{"status": "completed", "conclusion": "cancelled"}])
        )

    def test_running_or_missing_runs_have_no_verdict(self):
        self.assertIsNone(
            base_green.verdict(
                [GREEN_RUN, {"status": "in_progress", "conclusion": None}]
            )
        )
        self.assertIsNone(base_green.verdict([]))


class MainTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = unittest.mock.patch.dict(
            os.environ, {"PASSLEDGER_DB": str(Path(self.tmp.name) / "ledger.sqlite3")}
        )
        env.start()
        self.addCleanup(env.stop)

    def test_green_verdict_is_cached_and_not_asked_again(self):
        with unittest.mock.patch.object(
            base_green, "fetch", return_value=[GREEN_RUN]
        ) as fetch:
            self.assertEqual(base_green.main(["owner/repo", "abc"]), 0)
            self.assertEqual(base_green.main(["owner/repo", "abc"]), 0)
        fetch.assert_called_once_with("owner/repo", "abc")

    def test_pending_verdict_is_not_cached(self):
        with unittest.mock.patch.object(base_green, "fetch", return_value=[]) as fetch:
            self.assertEqual(base_green.main(["owner/repo", "abc"]), 1)
            self.assertEqual(base_green.main(["owner/repo", "abc"]), 1)
        self.assertEqual(fetch.call_count, 2)

    def test_unreachable_github_proves_nothing(self):
        with unittest.mock.patch.object(
            base_green, "fetch", side_effect=OSError("offline")
        ):
            self.assertEqual(base_green.main(["owner/repo", "abc"]), 1)
        self.assertFalse((Path(self.tmp.name) / "base" / "abc").exists())
