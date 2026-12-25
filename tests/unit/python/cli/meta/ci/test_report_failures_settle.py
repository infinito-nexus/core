# covers: tests/unit/python/cli/meta/ci/report_failures.json meta/distros.yml
from __future__ import annotations

import copy
import io
import json
import re
import subprocess
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs

from cli.meta.ci.failure_rows import Failure, issue_body
from cli.meta.ci.report_failures import finished_runs, main
from utils.cache.files import read_text

LIVE = json.loads(read_text(str(Path(__file__).with_name("report_failures.json"))))
REPO = "infinito-nexus/core"
AUTHOR = "github-actions[bot]"
STRANGER = "somebody"
LABEL = "💥 ci-failure"
LINT = {"name": "🧹 Lint", "conclusion": "success", "html_url": ""}
CURRENT = "51390855281"
RUNS = f"https://github.com/{REPO}/actions/runs"
CHECKMK, WORDPRESS, XWIKI, PRETIX, NEXTCLOUD, OPENWEBUI = (
    4249,
    4251,
    4304,
    4430,
    4486,
    3606,
)
CHECKMK_ROW = Failure("compose", "2", "multi", "fedora", "zfs", "amd64")
CHECKMK_COMMENT = (
    "Every failed deploy of this report has a later pass on `main`. The pass "
    "may be on another distro or filesystem; each line names where it failed "
    "and where it passed.\n\n"
    "- `compose` variant `2` on a `multi` node on `fedora`/`zfs` [`amd64`]"
    " — artifact `rescue-diagnostics-compose-web-app-checkmk-2-multi-fedora-zfs-amd64`"
    f", passed on `arch`/`zfs` in {RUNS}/50373627740/job/155509623434\n"
)


class Display:
    def decode(self, text: str) -> str | None:
        return LIVE["roles"].get(text)


class GitHub:
    """
    Args:
        numbers: the issues that are open.
    """

    def __init__(self, *numbers: int) -> None:
        live = copy.deepcopy(LIVE)
        self.issues = {
            issue["number"]: issue
            for issue in live["issues"]
            if issue["number"] in numbers
        }
        self.comments = live["comments"]
        self.jobs = live["jobs"]
        self.variants = {role: [{}] * n for role, n in live["variants"].items()}
        self.unreadable: set[str] = set()
        self.pull_requests: set[str] = set()
        self.refused: set[str] = set()
        self.calls: list[list[str]] = []

    def comment(self, number: int, author: str, body: str) -> None:
        self.issues[number]["comments"] += 1
        self.comments.setdefault(str(number), []).append(
            {"author": author, "body": body}
        )

    def _runs(self, query: dict[str, list[str]]) -> list[str]:
        return [
            run
            for run, jobs in self.jobs.items()
            if (query["status"] == ["failure"])
            == any(job["conclusion"] == "failure" for job in jobs)
            and (query.get("event") != ["push"] or run not in self.pull_requests)
        ]

    def _read(self, path: str) -> list:
        if found := re.search(r"/actions/runs/(\d+)/jobs\?", path):
            if found[1] in self.unreadable:
                raise subprocess.CalledProcessError(1, ["gh"])
            return self.jobs[found[1]]
        if "/workflows/7/runs?branch=main&" in path:
            return self._runs(parse_qs(path.partition("?")[2]))
        if found := re.search(r"/issues/(\d+)/comments\?", path):
            return self.comments[found[1]]
        if "/issues?" in path:
            query = parse_qs(path.partition("?")[2])
            return {(LABEL, "open"): list(self.issues.values())}[
                query["labels"][0], query["state"][0]
            ]
        return {f"repos/{REPO}/actions/runs/{CURRENT}": [7]}[path]

    @staticmethod
    def _fields(entry: dict, jq: str) -> dict:
        return {key: entry[key] for key in entry if key in re.findall(r"\w+", jq)}

    def __call__(self, args: list[str]) -> str:
        """
        Args:
            args: arguments of one gh call.

        Returns:
            What gh prints: one line per entry, only the fields the jq filter
            names, and only the first page without ``--paginate``.
        """
        self.calls.append(args)
        if self.refused.intersection(args):
            raise subprocess.CalledProcessError(1, ["gh", *args])
        if args[0] == "api":
            path = next(arg for arg in args if arg.startswith("repos/"))
            entries = self._read(path)
            if "--paginate" not in args and "per_page" in path:
                entries = entries[: int(parse_qs(path)["per_page"][0])]
            return "".join(
                f"{json.dumps(self._fields(entry, args[-1]))}\n"
                if isinstance(entry, dict)
                else f"{entry}\n"
                for entry in entries
            )
        if args[:2] == ["issue", "list"]:
            return json.dumps(list(self.issues.values()))
        if args[:2] == ["run", "download"]:
            raise subprocess.CalledProcessError(1, ["gh", *args])
        return ""

    def run(self, *switches: str) -> str:
        """
        Args:
            switches: further arguments of the program.

        Returns:
            What the program printed.
        """
        printed = io.StringIO()
        with (
            patch("cli.meta.ci.report_failures._gh", self),
            patch("cli.meta.ci.failure_rows.display_names", Display),
            patch(
                "cli.meta.ci.report_failures.get_variant_overrides_only",
                return_value=self.variants,
            ),
            redirect_stdout(printed),
        ):
            main(
                [
                    f"--run-id={CURRENT}",
                    f"--repo={REPO}",
                    f"--author={AUTHOR}",
                    "--history=30",
                    *switches,
                ]
            )
        return printed.getvalue()

    @property
    def writes(self) -> list[list[str]]:
        return [args for args in self.calls if args[0] != "api"]

    @property
    def closed(self) -> dict[int, list[str]]:
        """
        Returns:
            Issue number -> ids of the jobs its closing comment links.
        """
        return {
            int(args[2]): re.findall(r"/job/(\d+)", args[-1])
            for args in self.writes
            if args[:2] == ["issue", "close"]
        }


class TestLiveIssues(unittest.TestCase):
    def test_the_proven_issues_close_and_the_others_stay(self) -> None:
        github = GitHub(CHECKMK, WORDPRESS, XWIKI, PRETIX, NEXTCLOUD, OPENWEBUI)
        github.run()
        self.assertEqual(
            github.closed,
            {
                CHECKMK: ["155509623434"],
                XWIKI: ["158834272527"],
                NEXTCLOUD: ["158357591511", *["158834249517"] * 4],
            },
        )
        self.assertEqual(len(github.writes), 3)

    def test_closing_writes_one_comment_and_the_reason(self) -> None:
        github = GitHub(CHECKMK)
        github.run()
        self.assertEqual(
            github.writes,
            [
                [
                    "issue",
                    "close",
                    str(CHECKMK),
                    "--repo",
                    REPO,
                    "--reason",
                    "completed",
                    "--comment",
                    CHECKMK_COMMENT,
                ]
            ],
        )

    def test_a_clearnet_failure_with_a_green_onion_row_stays(self) -> None:
        github = GitHub(PRETIX)
        printed = github.run()
        self.assertEqual(github.writes, [])
        self.assertIn(f"#{PRETIX} web-app-pretix stays open, 0 of 1 proven", printed)

    def test_a_mesh_failure_on_both_nets_with_a_green_direct_row_stays(self) -> None:
        github = GitHub(OPENWEBUI)
        printed = github.run()
        self.assertEqual(github.writes, [])
        self.assertIn(f"#{OPENWEBUI} web-app-openwebui stays open, 0 of 1", printed)

    def test_a_partly_repaired_issue_only_prints_its_open_rows(self) -> None:
        github = GitHub(WORDPRESS)
        printed = github.run()
        self.assertEqual(github.writes, [])
        still_open = [
            line.split(" — ")[0] for line in printed.splitlines() if line[:2] == "- "
        ]
        self.assertIn(
            f"#{WORDPRESS} web-app-wordpress stays open, 1 of 3 proven", printed
        )
        self.assertEqual(
            still_open,
            [
                "- `compose` variant `1` on a `tor` node on `centos`/`btrfs` [`amd64`]",
                "- `swarm` variant `0` on a `multi` node on `ubuntu`/`btrfs` [`arm64`]",
            ],
        )


class TestWhoseRowsCount(unittest.TestCase):
    def _report(self, role: str) -> str:
        return issue_body(
            role,
            [CHECKMK_ROW._replace(network="tor", architecture="arm64")],
            run_url=f"{RUNS}/{CURRENT}",
            excerpt="$(touch /tmp/pwned)",
        )

    def test_a_report_of_a_stranger_changes_nothing(self) -> None:
        for body in (self._report("web-app-checkmk"), "Role **broken", ""):
            with self.subTest(body[:20]):
                github = GitHub(CHECKMK)
                github.comment(CHECKMK, STRANGER, body)
                github.run()
                self.assertEqual(github.writes[0][-1], CHECKMK_COMMENT)

    def test_the_same_report_of_the_program_keeps_the_issue_open(self) -> None:
        github = GitHub(CHECKMK)
        github.comment(CHECKMK, AUTHOR, self._report("web-app-checkmk"))
        github.run()
        self.assertEqual(github.writes, [])

    def test_a_note_above_a_report_does_not_drop_its_rows(self) -> None:
        github = GitHub(CHECKMK)
        body = self._report("web-app-checkmk")
        github.comment(CHECKMK, AUTHOR, f"> being looked at\n\n{body}")
        self.assertIn("no report of this program", github.run())
        self.assertEqual(github.writes, [])

    def test_a_report_about_another_role_keeps_the_issue_open(self) -> None:
        github = GitHub(CHECKMK)
        github.comment(CHECKMK, AUTHOR, self._report("web-app-xwiki"))
        self.assertIn("report another role", github.run())
        self.assertEqual(github.writes, [])

    def test_an_issue_the_program_must_not_settle_stays(self) -> None:
        edits = {
            "did not open it": {"author": STRANGER},
            "somebody reopened it": {"state_reason": "reopened"},
            "are no report": {"title": "CI failure: web-app-xwiki"},
            "no report of this program": {"body": "Role **web-app-checkmk** is red"},
        }
        for reason, edit in edits.items():
            with self.subTest(reason):
                github = GitHub(CHECKMK)
                github.issues[CHECKMK].update(edit)
                self.assertIn(reason, github.run())
                self.assertEqual(github.writes, [])

    def test_one_unreadable_issue_does_not_hold_up_the_others(self) -> None:
        github = GitHub(CHECKMK, XWIKI)
        github.issues[CHECKMK]["body"] = "edited"
        github.run()
        self.assertEqual(list(github.closed), [XWIKI])


class TestRefusals(unittest.TestCase):
    def test_an_issue_with_unreadable_comments_stays_alone(self) -> None:
        github = GitHub(NEXTCLOUD, XWIKI)
        path = f"repos/{REPO}/issues/{NEXTCLOUD}/comments?per_page=100"
        github.refused.add(path)
        self.assertIn("its comments are not readable", github.run())
        self.assertEqual(list(github.closed), [XWIKI])

    def test_an_issue_github_does_not_close_does_not_stop_the_next(self) -> None:
        github = GitHub(CHECKMK, XWIKI)
        github.refused.add(str(CHECKMK))
        printed = github.run()
        self.assertIn(f"#{CHECKMK} web-app-checkmk stays open", printed)
        self.assertNotIn(f"closed #{CHECKMK}", printed)
        self.assertIn(f"closed #{XWIKI}", printed)


class TestGone(unittest.TestCase):
    def test_a_gone_role_stays_open(self) -> None:
        github = GitHub(CHECKMK)
        del github.variants["web-app-checkmk"]
        self.assertIn("the role web-app-checkmk is gone", github.run())
        self.assertEqual(github.writes, [])

    def test_a_gone_variant_stays_open(self) -> None:
        github = GitHub(CHECKMK)
        github.variants["web-app-checkmk"].pop()
        self.assertIn("variant is gone", github.run())
        self.assertEqual(github.writes, [])


class TestRuns(unittest.TestCase):
    def test_a_failure_of_the_current_run_keeps_the_issue_open(self) -> None:
        github = GitHub(CHECKMK)
        name = next(
            job["name"] for job in github.jobs[CURRENT] if "Checkmk" in job["name"]
        )
        github.jobs[CURRENT] = [{"name": name, "conclusion": "failure", "html_url": ""}]
        github.run()
        self.assertEqual(github.closed, {})

    def test_a_failure_on_a_later_page_of_a_run_counts(self) -> None:
        github = GitHub(CHECKMK)
        red = next(
            job for job in LIVE["jobs"]["50373627740"] if "Checkmk" in job["name"]
        )
        github.jobs["51121659535"] = [LINT] * 30 + [{**red, "conclusion": "failure"}]
        github.run()
        self.assertEqual(github.writes, [])

    def test_only_the_current_run_is_read_in_small_pages(self) -> None:
        github = GitHub(CHECKMK)
        github.run()
        small = [arg for call in github.calls for arg in call if "?per_page=30" in arg]
        self.assertEqual(
            small, [f"repos/{REPO}/actions/runs/{CURRENT}/jobs?per_page=30"]
        )

    def test_a_run_github_refuses_in_full_pages_still_proves(self) -> None:
        github = GitHub(CHECKMK)
        github.refused.add(f"repos/{REPO}/actions/runs/50373627740/jobs?per_page=100")
        github.run()
        self.assertEqual(list(github.closed), [CHECKMK])

    def test_an_older_run_proves_nothing_past_an_unreadable_one(self) -> None:
        github = GitHub(CHECKMK, XWIKI)
        github.unreadable.add("51121659535")
        self.assertIn("run 51121659535 is not readable", github.run())
        self.assertEqual(list(github.closed), [XWIKI])

    def test_a_pull_request_from_the_main_of_a_fork_proves_nothing(self) -> None:
        github = GitHub(CHECKMK)
        github.pull_requests.add("50373627740")
        github.run()
        self.assertEqual(github.writes, [])

    def test_a_failure_after_the_issue_closed_opens_a_new_issue(self) -> None:
        github = GitHub()
        github.jobs[CURRENT] = [
            {
                "name": "x / 0️⃣ Batch / 🐳🌈🛣️🎩🦓🖥️🍇𓏛Checkmk#2",
                "conclusion": "failure",
                "html_url": "",
            }
        ]
        github.run()
        self.assertEqual(
            [args[:2] for args in github.writes if args[0] == "issue"],
            [["issue", "list"], ["issue", "create"]],
        )

    def test_the_runs_before_the_current_one_come_newest_first(self) -> None:
        github = GitHub()
        github.jobs = {
            "51390855290": [],
            CURRENT: [],
            "40": [],
            "30": [{"conclusion": "failure"}],
            "20": [],
        }
        with patch("cli.meta.ci.report_failures._gh", github):
            self.assertEqual(finished_runs(CURRENT, REPO, 4), [40, 30])


class TestDryRun(unittest.TestCase):
    def test_it_prints_both_halves_and_only_reads(self) -> None:
        github = GitHub(CHECKMK)
        github.jobs[CURRENT].append(
            {
                "name": "x / 0️⃣ Batch / 🐳🌐🛣️🎩🦓🖥️🍇𓏛XWiki#0",
                "conclusion": "failure",
                "html_url": "",
            }
        )
        printed = github.run("--dry-run")
        self.assertIn("would report web-app-xwiki", printed)
        self.assertIn(f"would close as completed with:\n{CHECKMK_COMMENT}", printed)
        self.assertEqual(github.writes, [])


if __name__ == "__main__":
    unittest.main()
