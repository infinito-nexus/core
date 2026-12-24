# covers: utils/github/role_proof/verdict.py
from __future__ import annotations

import unittest
from dataclasses import replace

from utils.github.role_proof.model import (
    FAILED,
    PARTIAL,
    PASSED,
    SKIPPED,
    UNREADABLE,
)
from utils.github.role_proof.verdict import (
    COVERED,
    NOT_RUN,
    UNTESTED,
    Report,
    verdicts,
)

from ._samples import BROWSER, SHA, TAIGA, browser, cli, installation, role

APP = TAIGA.role
ABSENT = "web-app-zulip"
HELPER = "test-e2e-cli"
NEEDS_OWN_TEST = frozenset({APP, ABSENT}).__contains__


def state(name, *rows):
    (found,) = verdicts([name], rows, NEEDS_OWN_TEST)
    return found.state


def ran(name, *runs):
    return installation(TAIGA, role(name, *runs))


class TestVerdicts(unittest.TestCase):
    def test_what_one_row_proves(self):
        cases = {
            "a passed browser test": ([browser(passed=1, skipped=9)], PASSED),
            "a flaky test alone": ([browser(flaky=1)], PASSED),
            "a passed command line test": ([cli(PASSED)], PASSED),
            "a failed test beside passed ones": (
                [browser(passed=9, failed=1), cli(PASSED)],
                FAILED,
            ),
            "a failed pass after a good one": (
                [browser(passed=9), browser(failed=1)],
                FAILED,
            ),
            "a report nobody can read": (
                [replace(BROWSER, counts=None), cli(PASSED)],
                FAILED,
            ),
            "a swarm row, whose log shows no result": ([cli(UNREADABLE)], UNREADABLE),
            "a swarm row with a browser test": (
                [browser(passed=9), cli(UNREADABLE)],
                PASSED,
            ),
            "everything skipped": ([browser(skipped=4), cli(SKIPPED)], SKIPPED),
            "a command line test in part": (
                [browser(skipped=4), cli(PARTIAL)],
                PARTIAL,
            ),
            "an empty report": ([browser()], SKIPPED),
            "no test at all": ([], UNTESTED),
        }
        for name, (runs, expected) in cases.items():
            with self.subTest(name):
                self.assertEqual(state(APP, ran(APP, *runs)), expected)

    def test_one_row_with_a_passed_test_outweighs_the_others(self):
        rows = [ran(APP, cli(result)) for result in (FAILED, PASSED, SKIPPED)]
        self.assertEqual(state(APP, *rows), PASSED)

    def test_a_role_no_row_ran_says_so(self):
        self.assertEqual(state(ABSENT, ran(APP, cli(PASSED))), NOT_RUN)

    def test_a_row_without_a_result_file_proves_nothing(self):
        blind = replace(ran(APP, cli(PASSED)), proof=None)
        self.assertEqual(state(APP, blind), NOT_RUN)

    def test_a_helper_is_covered_by_a_row_that_ran_it_and_by_nothing_else(self):
        self.assertEqual(state(HELPER, ran(HELPER)), COVERED)
        for result in (PARTIAL, SKIPPED, UNREADABLE):
            self.assertEqual(state(HELPER, ran(HELPER, cli(result))), COVERED)
        self.assertEqual(state(HELPER, ran(APP, cli(PASSED))), NOT_RUN)
        self.assertEqual(state(HELPER, ran(HELPER, cli(FAILED))), FAILED)

    def test_missing_roles_stand_on_top(self):
        both = installation(
            TAIGA, role(APP, cli(PASSED)), role("web-app-aaa", cli(PASSED))
        )
        found = verdicts([APP, "web-app-aaa", ABSENT], [both], NEEDS_OWN_TEST)
        self.assertEqual([entry.role for entry in found], [ABSENT, "web-app-aaa", APP])


class TestReport(unittest.TestCase):
    def test_it_is_proven_only_when_everything_holds(self):
        good = ran(APP, cli(PASSED))
        judged = verdicts([APP], [good], NEEDS_OWN_TEST)
        proven = Report(SHA, judged, (), (good,), complete=True)
        self.assertTrue(proven.proven)

        def beside(**changed):
            return replace(proven, installations=(good, replace(good, **changed)))

        cases = {
            "a missing role": replace(
                proven, roles=verdicts([APP, ABSENT], [good], NEEDS_OWN_TEST)
            ),
            "a failed row": beside(conclusion="failure"),
            "a cancelled row": beside(conclusion="cancelled"),
            "a row that never ended": beside(conclusion=None),
            "a green row without a file": beside(proof=None),
            "a green row with a failed test": beside(
                proof=ran(HELPER, cli(FAILED)).proof
            ),
            "no row at all": replace(proven, roles=(), installations=()),
            "a cut list of files": replace(proven, complete=False),
        }
        for name, report in cases.items():
            with self.subTest(name):
                self.assertFalse(report.proven)


if __name__ == "__main__":
    unittest.main()
