# covers: .github/workflows/*.yml
from __future__ import annotations

import re
import unittest
from typing import TYPE_CHECKING, Any

from tests.utils.ci.workflow.expression import render
from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping

WORKFLOWS = PROJECT_ROOT / ".github/workflows"
LOCAL = "./.github/workflows/"
BRANCH = "feature/x"
PUSH = "entry-push-latest.yml"
MANUAL = "entry-manual-steer.yml"
PULL_REQUEST = "entry-pr-change-orchestrate.yml"
CLOSED = "entry-pr-closed-cancel-workflows.yml"
RELEASE = "call-release-version.yml"
FORK_JOBS = ("build-ci-images-fork", "images-mirror-missing-fork")
ENTRIES = (
    (PUSH, "push"),
    (MANUAL, "workflow_dispatch"),
    (PULL_REQUEST, "pull_request"),
    (PULL_REQUEST, "pull_request_target"),
)
_INPUT = re.compile(r"inputs\.(\w+)")


def github(event: str, commit: str, branch: str) -> dict[str, Any]:
    """
    Args:
        event: the event that starts the run.
        commit: the commit the run tests.
        branch: the branch it was pushed to.

    Returns:
        The ``github`` context of that run; a pull request run sees another
        commit as ``github.sha`` than the head, like on GitHub.
    """
    context = {
        "repository": "example/core",
        "event_name": event,
        "run_id": 1,
        "ref_name": branch,
        "ref": f"refs/heads/{branch}",
        "sha": commit,
        "event": {},
    }
    if event.startswith("pull_request"):
        target = event == "pull_request_target"
        context |= {
            "ref_name": "main" if target else "7/merge",
            "ref": "refs/heads/main" if target else "refs/pull/7/merge",
            "sha": "tip-of-main" if target else f"merge-of-{commit}",
            "event": {
                "action": "synchronize",
                "pull_request": {"number": 7, "head": {"sha": commit}},
            },
        }
    return context


def _group(block: Mapping[str, Any]) -> str:
    return (block.get("concurrency") or {}).get("group", "")


def _starts(name: str, job_name: str, run: Mapping[str, Any]) -> bool:
    fork = name == PULL_REQUEST and run["event_name"] == "pull_request_target"
    return job_name in FORK_JOBS or not fork


def _called(job: Mapping[str, Any]) -> str:
    uses = str(job.get("uses", ""))
    called = uses.removeprefix(LOCAL) if uses.startswith(LOCAL) else ""
    return "" if called == RELEASE else called


def _passed(
    job: Mapping[str, Any], called: str, context: Mapping[str, Any]
) -> dict[str, Any]:
    workflow = load_yaml_any(str(WORKFLOWS / called))
    blocks = (workflow, *workflow["jobs"].values())
    read = {name for block in blocks for name in _INPUT.findall(_group(block))}
    return {
        key: render(str(value), context)
        for key, value in (job.get("with") or {}).items()
        if key in read
    }


def groups(
    name: str, run: Mapping[str, Any], scope: str, given: Mapping[str, Any]
) -> Iterator[tuple[str, str]]:
    """
    Args:
        name: file name of the workflow to walk.
        run: the ``github`` context of the run.
        scope: value of the repository variable ``CI_CONCURRENCY_SCOPE``.
        given: the inputs its caller passes.

    Yields:
        The place and the rendered key of every concurrency group the
        workflow and the ones it calls declare. A release is left out: it runs
        on main only, one after the other. So is what a ``pull_request_target``
        run does not start, every job beside :data:`FORK_JOBS`.
    """
    workflow = load_yaml_any(str(WORKFLOWS / name))
    context = {
        "github": run,
        "inputs": given,
        "matrix": {},
        "vars": {"CI_CONCURRENCY_SCOPE": scope},
    }
    jobs = {
        f"{name}:{job_name}": job
        for job_name, job in workflow["jobs"].items()
        if _starts(name, job_name, run)
    }
    for place, block in {name: workflow, **jobs}.items():
        if _group(block):
            yield place, render(_group(block), context)
    for place, job in jobs.items():
        if called := _called(job):
            for below, key in groups(called, run, scope, _passed(job, called, context)):
                yield f"{place} > {below}", key


def keys(entry: str, run: Mapping[str, Any]) -> dict[str, str]:
    """
    Args:
        entry: file name of the workflow that starts the run.
        run: the ``github`` context of the run.

    Returns:
        The rendered key of every group of the run by its place.
    """
    return dict(groups(entry, run, "", {}))


class TestCommitsShareNoGroup(unittest.TestCase):
    def test_two_commits_never_share_a_group(self) -> None:
        for entry, event in ENTRIES:
            older = keys(entry, github(event, "aaa", BRANCH))
            newer = keys(entry, github(event, "bbb", BRANCH))
            self.assertEqual(list(older), list(newer))
            self.assertGreater(len(older), 1)
            for place, key in older.items():
                with self.subTest(event=event, place=place):
                    self.assertNotEqual(key, newer[place])

    def test_a_second_run_of_one_commit_meets_the_first(self) -> None:
        for entry, event in ENTRIES:
            with self.subTest(entry=entry, event=event):
                first = keys(entry, github(event, "aaa", BRANCH))
                self.assertEqual(first, keys(entry, github(event, "aaa", BRANCH)))
        pushed = keys(PUSH, github("push", "aaa", BRANCH))
        started = keys(MANUAL, github("workflow_dispatch", "aaa", BRANCH))
        self.assertEqual(pushed[PUSH], started[MANUAL])

    def test_runs_on_main_keep_their_one_queue(self) -> None:
        found = {
            keys(entry, github(event, commit, "main"))[entry]
            for entry, event in ENTRIES[:2]
            for commit in ("aaa", "bbb")
        }
        self.assertEqual(len(found), 1)

    def test_the_repo_scope_still_serialises_equal_installations(self) -> None:
        older, newer = (
            {
                place: key
                for place, key in groups(
                    PUSH, github("push", commit, BRANCH), "repo", {}
                )
                if place.endswith("call-test-deploy.yml:deploy")
            }
            for commit in ("aaa", "bbb")
        )
        self.assertTrue(older)
        self.assertEqual(older, newer)

    def test_closing_a_pull_request_enters_the_group_of_its_last_commit(self) -> None:
        running = keys(PULL_REQUEST, github("pull_request", "aaa", BRANCH))
        for commit, meets in (("aaa", True), ("bbb", False)):
            with self.subTest(commit=commit):
                closing = github("pull_request_target", commit, BRANCH)
                key = keys(CLOSED, closing)[CLOSED]
                self.assertEqual(key == running[PULL_REQUEST], meets)


if __name__ == "__main__":
    unittest.main()
