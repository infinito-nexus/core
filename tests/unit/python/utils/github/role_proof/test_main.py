# covers: utils/github/role_proof/__main__.py roles/test-e2e-cli/tasks/run_one.yml
from __future__ import annotations

import subprocess
import tempfile
import unittest
from dataclasses import replace
from functools import partial
from pathlib import Path
from unittest.mock import patch

from utils.cache.files import read_text
from utils.github.role_proof import __main__ as program
from utils.github.role_proof.model import FAILED, PASSED, ProofError, parsed
from utils.github.role_proof.pull_request import MARKER, STATUS_CONTEXT, MovedError
from utils.roles.mapping import ROLE_FILE_META_MAIN

from ._samples import (
    BASE,
    EMPTY,
    PULL_REQUEST,
    REPO,
    RUN,
    SHA,
    TAIGA,
    artifact,
    cli,
    cli_log,
    job,
    role,
    row,
    title,
)

APP = TAIGA.role
GOOD = role(APP, cli(PASSED))
BAD = role(APP, cli(FAILED))


def github(*ran):
    return replace(
        EMPTY,
        jobs=[job(title(TAIGA), "success")],
        artifacts=[artifact(TAIGA, *ran)],
        files=[f"roles/{APP}/{ROLE_FILE_META_MAIN}"],
        roles=[APP],
    )


def refusing(gh, call, args):
    if any(part.endswith(call) for part in args):
        raise subprocess.CalledProcessError(1, "gh")
    return gh(args)


def fields(write):
    given = dict(part.split("=", 1) for part in write[3::2])
    return write[0], write[1].removeprefix(f"repos/{REPO}/"), given


class TestReport(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.summary = Path(folder.name) / "summary.md"
        self.summary.write_text("before\n", encoding="utf-8")

    def start(self, gh):
        arguments = ["report", "--repo", REPO, "--base", BASE, "--sha", SHA]
        arguments += ["--run-id", str(RUN), "--summary", str(self.summary)]
        with patch.object(program, "run_gh", gh):
            program.main(arguments)

    def publish(self, gh):
        self.start(gh)
        return list(map(fields, gh.writes))

    def assert_stays_pending(self, error, gh, writes):
        with self.assertRaises(error):
            self.start(gh)
        self.assertEqual([fields(write)[2]["state"] for write in writes], ["pending"])

    def test_comment_and_summary_carry_one_page_and_the_status_comes_last(self):
        first, comment, last = self.publish(github(GOOD))
        for method, path, given in (first, last):
            self.assertEqual((method, path), ("POST", f"statuses/{SHA}"))
            self.assertEqual(given["context"], STATUS_CONTEXT)
        self.assertEqual(
            [first[2]["state"], last[2]["state"]],
            ["pending", "success"],
        )
        self.assertEqual(comment[:2], ("POST", "issues/7/comments"))
        marker, body = comment[2]["body"].split("\n", 1)
        self.assertEqual(marker, MARKER)
        self.assertIn(SHA, body)
        self.assertEqual(read_text(str(self.summary)), "before\n" + body)

    def test_the_status_fails_with_a_failed_test_row_or_a_cut_list(self):
        good = github(GOOD)
        cut = {**PULL_REQUEST, "changed_files": 2}
        cases = {
            "nothing": (good, "success"),
            "a failed test": (github(BAD), "failure"),
            "a failed row": (
                replace(good, jobs=[job(title(TAIGA), "failure")]),
                "failure",
            ),
            "no result file": (replace(good, artifacts=[]), "failure"),
            "no row": (replace(good, jobs=[]), "failure"),
            "a file GitHub did not list": (replace(good, judged=cut), "failure"),
        }
        for name, (gh, expected) in cases.items():
            with self.subTest(name):
                *_, (_, _, given) = self.publish(gh)
                self.assertEqual(given["state"], expected)

    def test_without_a_pull_request_only_the_summary_gets_a_line(self):
        self.assertEqual(self.publish(replace(github(GOOD), found=[])), [])
        before, line = read_text(str(self.summary)).splitlines()
        self.assertEqual(before, "before")
        self.assertIn(SHA, line)

    def test_a_pull_request_that_closes_meanwhile_gets_no_success(self):
        closed = {**PULL_REQUEST, "state": "closed"}
        gh = replace(github(GOOD), judged=closed)
        self.assert_stays_pending(MovedError, gh, gh.writes)

    def test_a_refused_call_leaves_no_success(self):
        for call in (
            f"/commits/{SHA}/pulls?per_page=100",
            f"/actions/runs/{RUN}/artifacts?per_page=100",
            "/zip",
            "/issues/7/comments",
        ):
            gh = github(GOOD)
            with self.subTest(call):
                self.assert_stays_pending(
                    subprocess.CalledProcessError,
                    partial(refusing, gh, call),
                    gh.writes,
                )


class TestRow(unittest.TestCase):
    def written(self, heading, name):
        with tempfile.TemporaryDirectory() as folder:
            log, output = Path(folder) / "ansible.log", Path(folder) / "proof.json"
            log.write_text(cli_log(name, 0, "good"), encoding="utf-8")
            arguments = ["row", "--commit", SHA, "--title", heading, "--role", name]
            arguments += ["--runtimes", f"{folder}/none.csv", "--log", str(log)]
            arguments += ["--reports", f"{folder}/none", "--output", str(output)]
            program.main(arguments)
            return parsed(read_text(str(output)))

    def test_the_file_of_a_row_is_what_the_report_accepts(self):
        for of in (
            row("svc-db-mariadb", mode="swarm", network="tor", tunnel=True),
            row("svc-db-mariadb", variant="", architecture="arm64"),
        ):
            with self.subTest(of):
                found = self.written(title(of), of.role)
                self.assertEqual(
                    (found.commit, found.label, found.row), (SHA, title(of), of)
                )
                ((entry),) = found.roles
                self.assertEqual((entry.role, entry.cli[0].result), (of.role, PASSED))

    def test_a_title_that_names_no_row_writes_no_file(self):
        with self.assertRaises(ProofError):
            self.written("🔍 Batch 0", APP)


if __name__ == "__main__":
    unittest.main()
