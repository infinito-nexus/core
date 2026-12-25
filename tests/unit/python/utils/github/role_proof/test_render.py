# covers: utils/github/role_proof/render.py docs/contributing/artefact/git/pull-request.md
from __future__ import annotations

import re
import unittest
from dataclasses import replace

from utils.cache import PROJECT_ROOT
from utils.cache.files import read_text
from utils.github.role_proof.model import (
    CLI_RESULTS,
    FAILED,
    MAX_COUNT,
    MAX_RUNS,
    MAX_SKIPS,
    PARTIAL,
    PASSED,
    SKIPPED,
    UNREADABLE,
    UPDATE,
)
from utils.github.role_proof.render import PAGE_BYTES, description, page
from utils.github.role_proof.skip import skip_line
from utils.github.role_proof.verdict import Report, verdicts

from ._samples import (
    EMPTY,
    RUN,
    SHA,
    TAIGA,
    browser,
    cli,
    installation,
    role,
    row,
)

APP = TAIGA.role
HELPER = "test-e2e-cli"


def report(rows, names):
    found = verdicts(names, rows, HELPER.__ne__)
    return Report(SHA, found, (), tuple(rows), complete=True)


def shown(judged):
    return page(judged, EMPTY.run.url)


def table(text):
    return [line for line in text.splitlines() if line.startswith("|")][2:]


def cells(line):
    return [cell.strip() for cell in line.strip("|").split("|")]


class TestPage(unittest.TestCase):
    def assert_all_differ(self, texts):
        self.assertEqual(len(set(texts)), len(texts), texts)

    def numbers_of(self, *runs):
        (line,) = table(
            shown(report([installation(TAIGA, role(APP, cli(PASSED), *runs))], [APP]))
        )
        return cells(line)[3]

    def test_a_role_line_holds_role_job_link_and_numbers(self):
        run = replace(browser(passed=7, flaky=2, skipped=1, failed=4), variant=3)
        ran = replace(installation(TAIGA, role(APP, run)), job_id=99)
        (line,) = table(shown(report([ran], [APP])))
        name, _, where, tests = cells(line)
        self.assertEqual(name, f"`{APP}`")
        self.assertIn(f"/actions/runs/{RUN}/job/99)", where)
        self.assertEqual(sorted(re.findall(r"\d+", tests)), list("12347"))

    def test_a_missing_role_stands_first_with_its_own_reason(self):
        ran = installation(
            TAIGA,
            role(APP, cli(PASSED)),
            role("web-app-gitea", cli(SKIPPED, "SKIP no runner")),
            role("web-app-xwiki"),
            role("web-app-jenkins", browser(failed=1)),
            role("web-svc-loki", cli(UNREADABLE)),
            role("web-svc-seaweedfs", cli(PARTIAL, "SKIP no bucket")),
        )
        missing = [
            "web-app-gitea",
            "web-app-jenkins",
            "web-app-xwiki",
            "web-app-zulip",
            "web-svc-loki",
            "web-svc-seaweedfs",
        ]
        rows = [cells(line) for line in table(shown(report([ran], [APP, *missing])))]
        self.assertEqual([name.strip("`") for name, *_ in rows], [*missing, APP])
        self.assertEqual(["MISSING" in cell[1] for cell in rows], [True] * 6 + [False])
        self.assert_all_differ([cell[1] for cell in rows])

    def test_a_role_nobody_saw_reads_differently_when_a_row_left_no_file(self):
        good = installation(TAIGA)
        self.assert_all_differ(
            [
                table(shown(report([ran], ["web-app-zulip"])))[0]
                for ran in (good, replace(good, proof=None))
            ]
        )

    def test_a_helper_takes_one_line_for_all_its_rows(self):
        ran = installation(TAIGA, role(HELPER))
        for count in (1, 3):
            rows = [replace(ran, job_id=70 + number) for number in range(count)]
            (line,) = table(shown(report(rows, [HELPER])))
            jobs, more = cells(line)[2].rsplit(")", 1)
            self.assertEqual(jobs.count("/job/"), 1)
            self.assertEqual(re.findall(r"\d+", more), ["2"] if count == 3 else [])

    def test_a_helper_shows_the_test_of_the_row_that_ran_one(self):
        tested = replace(
            installation(TAIGA, role(HELPER, cli(SKIPPED, "SKIP no runner"))), job_id=8
        )
        rows = [installation(TAIGA, role(HELPER)), tested]
        (line,) = table(shown(report(rows, [HELPER])))
        self.assertIn("/job/8)", line)
        self.assertIn("`SKIP no runner`", line)

    def test_what_a_browser_report_does_not_tell_is_said(self):
        known = browser(passed=1)
        texts = [
            self.numbers_of(run)
            for run in (
                known,
                replace(known, retried=True),
                replace(known, deploy_pass=UPDATE),
                replace(known, variant=1),
                replace(known, variant=None),
                replace(known, network="tor"),
                replace(known, counts=replace(known.counts, flaky=None)),
            )
        ]
        self.assert_all_differ(texts)
        self.assertNotIn("None", "".join(texts))

    def test_a_report_nobody_can_read_shows_no_number_of_tests(self):
        broken = replace(browser(passed=1), variant=None, counts=None)
        (line,) = table(shown(report([installation(TAIGA, role(APP, broken))], [APP])))
        self.assertNotRegex(cells(line)[3], r"\d")

    def test_rows_that_are_not_green_are_listed_with_job_and_reason(self):
        good = installation(TAIGA, role(APP, cli(PASSED)))
        rows = [
            good,
            replace(good, job_id=2, conclusion="failure"),
            replace(good, job_id=3, proof=None),
            replace(
                installation(TAIGA, role(APP, browser(failed=1))),
                job_id=4,
                conclusion="failure",
            ),
            replace(good, job_id=5, conclusion="<b>", label=None, proof=None),
        ]
        text = shown(report(rows, [APP]))
        listed = [line for line in text.splitlines() if line.startswith("- ")]
        jobs, reasons = zip(*(line.split("): ", 1) for line in listed), strict=True)
        self.assertEqual([job.rsplit("/", 1)[1] for job in jobs], list("2345"))
        self.assert_all_differ(reasons)
        self.assertNotIn("<b>", text)

    def test_a_row_for_all_variants_or_for_an_unknown_role_says_so(self):
        known = installation(TAIGA, role(APP, cli(PASSED)))
        every = installation(row(APP, variant=""), role(APP, cli(PASSED)))
        where = [
            cells(table(shown(report([ran], [APP])))[0])[2]
            for ran in (known, every, replace(known, role=None))
        ]
        self.assert_all_differ(where)
        self.assertEqual([APP in text for text in where], [True, True, False])

    def test_removed_roles_and_a_cut_file_list_are_said(self):
        whole = report([], [APP])
        removed = replace(whole, removed=("web-app-old",))
        cut = replace(whole, complete=False)
        self.assert_all_differ(list(map(shown, (whole, removed, cut))))
        self.assertIn("`web-app-old`", shown(removed))
        self.assertNotEqual(description(whole), description(cut))

    def test_nothing_touched_is_proven_and_no_row_is_not(self):
        good = installation(TAIGA, role(APP, cli(PASSED)))
        heads = [
            shown(report(rows, names)).splitlines()[2]
            for rows, names in (([good], [APP]), ([good], []), ([], []))
        ]
        self.assert_all_differ(heads)
        self.assertEqual([head.startswith("✅") for head in heads], [True, True, False])

    def test_each_line_tells_what_its_own_row_proved(self):
        rows = [
            replace(installation(TAIGA, role(APP, cli(result))), job_id=number)
            for number, result in enumerate((FAILED, UNREADABLE, PASSED), 1)
        ]
        lines = [cells(line) for line in table(shown(report(rows, [APP])))]
        jobs = [re.search(r"/job/(\d)", line[2])[1] for line in lines]
        self.assertEqual(jobs, ["3", "2", "1"])
        self.assertEqual([line[1][0] for line in lines], ["✅", "⚠", "⚠"])

    def test_a_passed_test_in_a_row_that_is_not_green_carries_a_warning(self):
        ran = installation(TAIGA, role(APP, cli(PASSED)), role(HELPER))
        red = replace(ran, job_id=1, conclusion="failure")
        both = table(shown(report([red, replace(ran, job_id=2)], [APP, HELPER])))
        alone = table(shown(report([red], [APP, HELPER])))
        proofs = [cells(line)[1] for line in [*both, *alone]]
        self.assertEqual([proof[0] for proof in proofs], ["✅", "✅", "⚠", "⚠", "⚠"])
        self.assertEqual(len(set(proofs)), 4)
        self.assertEqual(
            [re.search(r"/job/(\d)", line)[1] for line in both], ["2", "2", "1"]
        )

    def test_the_reason_of_a_missing_role_is_the_same_in_a_red_row(self):
        ran = installation(TAIGA, role(APP))
        reasons = [
            cells(table(shown(report([of], [APP])))[0])[1]
            for of in (ran, replace(ran, conclusion="failure"))
        ]
        self.assertEqual(*reasons)

    def test_a_long_table_names_every_role_before_it_repeats_one(self):
        names = [f"web-app-number-{n}" for n in range(150)]
        rows = [installation(TAIGA, *[role(name, cli(PASSED)) for name in names])] * 3
        text = shown(report(rows, names))
        self.assertLessEqual(len(text.encode()), PAGE_BYTES)
        lines = [cells(line)[0].strip("`") for line in table(text)]
        self.assertEqual(set(lines), set(names))
        self.assertEqual(lines, sorted(lines))
        self.assertGreater(len(lines), len(names))
        self.assertRegex(text, rf"\D{450 - len(lines)} .* 0 ")

    def test_a_table_too_long_for_every_role_says_how_many_it_leaves_out(self):
        names = [f"web-app-number-{n}" for n in range(500)]
        ran = installation(TAIGA, *[role(name, cli(PASSED)) for name in names])
        text = shown(report([ran], names))
        self.assertLessEqual(len(text.encode()), PAGE_BYTES)
        left = 500 - len(table(text))
        self.assertRegex(text, rf"\D{left} .* {left} ")
        self.assertLess(left, 400)

    def test_the_longest_row_a_file_can_hold_still_fits(self):
        word = "sixteenletterstt-letters"
        skip = skip_line(f"SKIP: {word} " + f"{word} " * 99)
        self.assertIn(word, skip)
        longest = max(CLI_RESULTS, key=len)
        run = replace(cli(longest, *[skip] * MAX_SKIPS), round=MAX_COUNT)
        ran = installation(TAIGA, role(APP, *[run] * MAX_RUNS))
        rows = [replace(ran, conclusion="failure", role="x" * 80)] * 99
        judged = replace(
            report([ran], [APP]),
            installations=tuple(rows),
            removed=tuple(f"web-app-{'x' * 60}-{n}" for n in range(99)),
        )
        text = shown(judged)
        self.assertEqual(len(table(text)), 1)
        self.assertLessEqual(len(text.encode()), PAGE_BYTES)

    def test_the_link_for_help_leads_to_a_section_of_this_project(self):
        text = shown(report([], [APP]))
        path, anchor = re.search(r"/blob/HEAD/([^#)]+)#([^)]+)\)", text).groups()
        headings = re.findall(
            r"^#+ (.+)$", read_text(str(PROJECT_ROOT / path)), re.MULTILINE
        )
        slugs = [
            re.sub(r"[^\w -]", "", heading).lower().replace(" ", "-")
            for heading in headings
        ]
        self.assertIn(anchor, slugs)

    def test_the_status_text_fits_the_limit_of_github(self):
        rows = [replace(installation(TAIGA), conclusion="failure")] * 9_999
        judged = report([], [f"web-app-n-{n}" for n in range(9_999)])
        judged = replace(judged, installations=tuple(rows), complete=False)
        self.assertLessEqual(len(description(judged)), 140)

    def test_a_role_name_no_folder_may_have_is_not_printed(self):
        judged = replace(report([], ["evil`|<b>"]), removed=("also|evil",))
        text = shown(judged)
        self.assertNotIn("evil", text)
        self.assertEqual(len(cells(table(text)[0])), 4)


if __name__ == "__main__":
    unittest.main()
