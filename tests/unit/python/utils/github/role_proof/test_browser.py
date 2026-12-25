# covers: utils/github/role_proof/browser.py utils/github/playwright_summary.py tests/unit/python/utils/github/role_proof/fixtures/**
from __future__ import annotations

import base64
import json
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import read_text
from utils.github.role_proof.browser import HTML_FILE, JUNIT_FILE, browser_runs
from utils.github.role_proof.model import (
    CANONICAL,
    INITIAL,
    UNMARKED,
    UPDATE,
    Counts,
)

from ._samples import FIXTURES, put_report, zipped

TAIGA = f"web-app-taiga/variant-0/{INITIAL}"


def embedded(report, damaged=b""):
    """The part of an HTML report that holds its data.

    Args:
        report: the content of its ``report.json``.
        damaged: what overwrites the start of the packed content.
    """
    whole = bytearray(zipped({"report.json": report}))
    start = whole.index(b"report.json") + len("report.json")
    whole[start : start + len(damaged)] = damaged
    return f"data:application/zip;base64,{base64.b64encode(whole).decode()}"


class TestBrowserRuns(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.reports = Path(folder.name)

    def put(self, report, place):
        put_report(report, self.reports / place)
        return self.reports / place

    def only(self, *retried):
        ((run,),) = browser_runs(self.reports, retried).values()
        return run

    def test_counts_of_the_four_real_reports(self):
        expected = {
            "passed": Counts(passed=2, failed=0, flaky=0, skipped=1),
            "failed": Counts(passed=1, failed=1, flaky=0, skipped=0),
            "flaky": Counts(passed=1, failed=0, flaky=1, skipped=0),
            "skipped": Counts(passed=0, failed=0, flaky=0, skipped=2),
        }
        for report in expected:
            self.put(report, f"web-app-{report}/variant-0/{INITIAL}")
        found = browser_runs(self.reports, ())
        self.assertEqual(
            {name: runs[0].counts for name, runs in found.items()},
            {f"web-app-{report}": counts for report, counts in expected.items()},
        )

    def test_two_variants_and_both_passes_stay_apart(self):
        self.put("passed", TAIGA)
        self.put("failed", f"web-app-taiga/variant-0/{UPDATE}")
        self.put("skipped", f"web-app-taiga/variant-1/{INITIAL}")
        found = browser_runs(self.reports, ())["web-app-taiga"]
        self.assertEqual(
            [(run.variant, run.deploy_pass, run.counts.failed) for run in found],
            [(0, INITIAL, 0), (0, UPDATE, 1), (1, INITIAL, 0)],
        )

    def test_a_folder_names_its_network_after_the_role(self):
        self.put("passed", TAIGA)
        self.put("passed", f"web-app-taiga+tor/variant-0/{INITIAL}")
        found = browser_runs(self.reports, ())["web-app-taiga"]
        self.assertEqual({run.network for run in found}, {CANONICAL, "tor"})

    def test_a_report_the_deploy_did_not_file_yet_still_counts(self):
        for place in ("web-app-taiga", "variant-x/initial"):
            self.put("passed", f"debian/web-app-taiga/{place}")
        self.assertEqual(
            [
                (run.variant, run.deploy_pass, run.counts.passed)
                for run in browser_runs(self.reports, ())["web-app-taiga"]
            ],
            [(None, INITIAL, 2), (None, UNMARKED, 2)],
        )

    def test_a_broken_junit_file_leaves_a_run_without_counts(self):
        place = self.put("passed", TAIGA)
        whole = read_text(str(FIXTURES / "passed.xml"))
        (place / JUNIT_FILE).write_text(whole[: len(whole) // 2], encoding="utf-8")
        self.assertIsNone(self.only().counts)

    def test_without_a_readable_html_report_flaky_is_unknown(self):
        html = self.put("flaky", TAIGA) / HTML_FILE
        whole = read_text(str(FIXTURES / "flaky.html"))
        odd = {
            f"stats {stats}": embedded(json.dumps({"stats": stats}).encode())
            for stats in (None, [], {}, {"flaky": "1"}, {"flaky": 3}, {"flaky": -1})
        }
        cases = {
            "cut": whole[: len(whole) // 2],
            "empty": "",
            "a damaged stream": embedded(b"{}", damaged=b"\xff" * 4),
            **odd,
        }
        for name, text in cases.items():
            with self.subTest(name):
                html.write_text(text, encoding="utf-8")
                self.assertEqual(
                    self.only().counts,
                    Counts(passed=2, failed=0, flaky=None, skipped=0),
                )
        html.unlink()
        self.assertIsNone(self.only().counts.flaky)

    def test_a_retried_run_is_marked_in_its_own_pass_only(self):
        self.put("passed", TAIGA)
        self.assertTrue(self.only(("web-app-taiga", INITIAL)).retried)
        self.assertFalse(self.only(("web-app-taiga", UPDATE)).retried)


if __name__ == "__main__":
    unittest.main()
