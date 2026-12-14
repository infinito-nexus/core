from __future__ import annotations

import json
import unittest

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar, trust_as_template

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles/web-app-hugo"
TASKS = [
    *load_yaml_any(str(ROLE / "tasks/03_github.yml"), default_if_missing=[]),
    *load_yaml_any(str(ROLE / "tasks/04_github_stage.yml"), default_if_missing=[]),
]
VARS = load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN), default_if_missing={})
FIELDS = VARS["HUGO_GITHUB_REPO_FIELDS"]
STEP = VARS["HUGO_GITHUB_COUNT_STEP"]
COUNTS = ("stargazers_count", "forks_count", "watchers_count")
ERROR = "HTTP Error 403: rate limit exceeded"
REPO = {
    "html_url": "https://github.com/gohugoio/hugo",
    "stargazers_url": "https://api.github.com/repos/gohugoio/hugo/stargazers",
    "watchers_count": 88_452,
    "stargazers_count": 88_452,
    "forks_count": 7_831,
    "contributors_url": "https://api.github.com/repos/gohugoio/hugo/contributors",
    "releases_url": "https://api.github.com/repos/gohugoio/hugo/releases{/id}",
    "pushed_at": "2026-12-12T08:00:00Z",
    "open_issues_count": 600,
}


def _templar(**variables) -> Templar:
    return Templar(
        loader=DataLoader(),
        variables={
            "HUGO_DOCS_SOURCE": True,
            "HUGO_GITHUB_REPO_FIELDS": FIELDS,
            "HUGO_GITHUB_COUNT_STEP": STEP,
            **variables,
        },
    )


def _task(module: str) -> dict:
    tasks = [*TASKS, *(child for task in TASKS for child in task.get("block", []))]
    return next(task for task in tasks if module in task)


def _staged(repo: dict) -> dict:
    content = _task("ansible.builtin.copy")["ansible.builtin.copy"]["content"]
    templar = _templar(hugo_github_repo={"status": 200, "json": repo})
    return json.loads(templar.template(trust_as_template(content)))


def _holds(task: dict, keyword: str, templar: Templar) -> bool:
    conditions = task.get(keyword, [])
    if isinstance(conditions, str):
        conditions = [conditions]
    return all(
        templar.evaluate_conditional(trust_as_template(condition))
        for condition in conditions
    )


def _failed_fetch_templar(staged: bool) -> Templar:
    return _templar(
        hugo_github_repo={"status": 403, "msg": ERROR},
        hugo_github_staged={"stat": {"exists": staged}},
        HUGO_GITHUB_REPO_URL=VARS["HUGO_GITHUB_REPO_URL"],
        HUGO_GITHUB_FILE="hugo.json",
    )


def _copies() -> list[dict]:
    tasks = [*TASKS, *(child for task in TASKS for child in task.get("block", []))]
    return [task for task in tasks if "ansible.builtin.copy" in task]


def _neutral() -> dict:
    return next(
        task
        for task in _copies()
        if task["ansible.builtin.copy"].get("force") is False
    )


def _failed_fetch(staged: bool) -> tuple[bool, bool, bool]:
    templar = _failed_fetch_templar(staged)
    report = _task("ansible.builtin.debug")
    return (
        _holds(_task("ansible.builtin.copy"), "when", templar),
        _holds(report, "when", templar),
        _holds(_neutral(), "when", templar),
    )


class TestTheStagedRepositoryInfo(unittest.TestCase):
    def test_only_the_configured_fields_are_staged(self):
        self.assertEqual(set(_staged(REPO)), set(FIELDS))

    def test_the_other_fields_are_staged_as_fetched(self):
        staged = _staged(REPO)
        for key in set(FIELDS) - set(COUNTS):
            with self.subTest(key=key):
                self.assertEqual(staged[key], REPO[key])

    def test_the_counts_are_rounded_down_to_the_step(self):
        staged = _staged(REPO)
        for key in COUNTS:
            with self.subTest(key=key):
                self.assertEqual(staged[key] % STEP, 0)
                self.assertTrue(REPO[key] - STEP < staged[key] <= REPO[key])

    def test_a_drift_below_the_step_leaves_the_staged_info_unchanged(self):
        drifted = {
            key: value + STEP - 1 - value % STEP
            for key, value in REPO.items()
            if key in COUNTS
        }
        pushed = {**REPO, **drifted, "pushed_at": "2026-12-12T09:00:00Z"}
        self.assertEqual(_staged(REPO), _staged(pushed))

    def test_a_count_crossing_the_step_changes_the_staged_info(self):
        crossed = {**REPO, "stargazers_count": REPO["stargazers_count"] + STEP}
        self.assertNotEqual(_staged(REPO), _staged(crossed))


class TestAFailedFetch(unittest.TestCase):
    def test_it_never_overwrites_the_staged_file_with_the_error(self):
        for staged in (True, False):
            with self.subTest(staged=staged):
                self.assertEqual(_failed_fetch(staged), (False, True, True))

    def test_the_fetch_authenticates_only_with_a_token(self):
        headers = _task("uri_retry")["uri_retry"]["headers"]
        templar = _templar(HUGO_GITHUB_TOKEN="abc")
        self.assertEqual(
            templar.template(trust_as_template(headers)),
            {"Authorization": "Bearer abc"},
        )
        anonymous = _templar(HUGO_GITHUB_TOKEN="")
        self.assertEqual(anonymous.template(trust_as_template(headers)), {})

    def test_the_report_names_the_fetch_error(self):
        message = _task("ansible.builtin.debug")["ansible.builtin.debug"]["msg"]
        for staged in (True, False):
            with self.subTest(staged=staged):
                rendered = _failed_fetch_templar(staged).template(
                    trust_as_template(message)
                )
                self.assertIn(ERROR, rendered)


if __name__ == "__main__":
    unittest.main()
