"""Which part of the pipeline a pull request event runs, and that a green fast
part is recognised by the name the pipeline really gives it."""

import json
import re
import shutil
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any

from . import PROJECT_ROOT
from ._fake_gh import logged_lines, run_with_fake_gh

SCRIPT_PATH = PROJECT_ROOT / "scripts" / "meta" / "resolve" / "pr" / "part.sh"
WORKFLOWS = PROJECT_ROOT / ".github" / "workflows"
REPOSITORY = "owner/repo"
CHECK_RUNS_GH_BODY = """\
echo "$*" >>"${GH_FAKE_LOG}"
[[ "${GH_FAKE_FAILS}" == "true" ]] && exit 1
printf '%s\\n' "${GH_FAKE_CHECK_RUNS}"
"""


def check_run(conclusion: str = "success", app: str = "github-actions") -> dict:
    return {"conclusion": conclusion, "app": {"slug": app}}


@unittest.skipUnless(
    shutil.which("jq"), "jq is required for the shell script under test"
)
class TestPullRequestPart(unittest.TestCase):
    def resolve(
        self,
        *runs: dict,
        draft: bool = False,
        head_repository: str = REPOSITORY,
        fails: bool = False,
    ) -> tuple[str, list[str]]:
        with tempfile.TemporaryDirectory() as temp_dir_str:
            temp_dir = Path(temp_dir_str)
            output_file = temp_dir / "output.txt"
            log = temp_dir / "gh.log"
            run_with_fake_gh(
                temp_dir,
                SCRIPT_PATH,
                CHECK_RUNS_GH_BODY,
                {
                    "DRAFT": json.dumps(draft),
                    "REPOSITORY": REPOSITORY,
                    "HEAD_REPOSITORY": head_repository,
                    "HEAD_SHA": "abc123",
                    "FAST_CHECK": "caller / fast",
                    "GITHUB_OUTPUT": str(output_file),
                    "GH_FAKE_LOG": str(log),
                    "GH_FAKE_FAILS": json.dumps(fails),
                    "GH_FAKE_CHECK_RUNS": json.dumps({"check_runs": list(runs)}),
                },
                check=True,
            )
            part = read_text(str(output_file)).strip().removeprefix("part=")
            return part, logged_lines(log)

    def test_a_draft_runs_the_fast_tests_without_asking_for_checks(self) -> None:
        self.assertEqual(self.resolve(check_run(), draft=True), ("fast", []))

    def test_green_fast_tests_of_this_commit_are_not_repeated(self) -> None:
        part, calls = self.resolve(check_run("failure"), check_run())
        self.assertEqual(part, "deploy")
        self.assertEqual(len(calls), 1)
        self.assertIn(f"/repos/{REPOSITORY}/commits/abc123/check-runs", calls[0])
        self.assertIn("check_name=caller / fast", calls[0])

    def test_everything_runs_without_a_green_check_of_the_actions_app(self) -> None:
        for runs in (
            [],
            [check_run("failure")],
            [check_run("cancelled")],
            [check_run(app="some-other-app")],
        ):
            with self.subTest(runs=runs):
                self.assertEqual(self.resolve(*runs)[0], "all")

    def test_everything_runs_when_the_checks_cannot_be_read(self) -> None:
        self.assertEqual(self.resolve(check_run(), fails=True)[0], "all")

    def test_a_check_on_the_branch_of_a_fork_counts_for_nothing(self) -> None:
        self.assertEqual(
            self.resolve(check_run(), head_repository="fork/repo"), ("all", [])
        )


class TestFastCheckName(unittest.TestCase):
    def test_the_entry_looks_for_the_name_the_fast_part_ends_in(self) -> None:
        done = load_yaml_any(str(WORKFLOWS / "call-orchestrator.yml"))["jobs"]["done"]
        names = re.search(
            r"inputs\.part == 'fast' && '([^']+)' \|\| '([^']+)'", done["name"]
        )
        self.assertIsNotNone(names)
        fast, whole = names.groups()
        self.assertNotEqual(fast, whole)

        jobs = load_yaml_any(str(WORKFLOWS / "entry-pr-change-orchestrate.yml"))["jobs"]
        caller = next(
            job
            for job, body in jobs.items()
            if str(body.get("uses", "")).endswith("/call-orchestrator.yml")
        )
        looked_for = next(
            step["env"]["FAST_CHECK"]
            for step in jobs["detect-pr-scope"]["steps"]
            if "FAST_CHECK" in step.get("env", {})
        )
        self.assertEqual(looked_for, f"{caller} / {fast}")


if __name__ == "__main__":
    unittest.main()
