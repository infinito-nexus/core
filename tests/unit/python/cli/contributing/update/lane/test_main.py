# covers: cli/contributing/update/lane/__main__.py cli/contributing/update/merge/github.py
from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

import cli.contributing.update.lane.__main__ as lane_main
from cli.contributing.update.label import PATCH, UPDATE
from cli.contributing.update.merge import github

REPO = "infinito-nexus/core"
RULES = json.dumps(
    [{"author": "infinito-nexus-updater[bot]", "labels": [UPDATE.name, PATCH.name]}]
)


def pull_request(**overrides):
    pr = {
        "number": 7,
        "draft": False,
        "user": {"login": "infinito-nexus-updater[bot]"},
        "head": {
            "ref": "update/docker-image-versions-20261204-abc1234",
            "repo": {"full_name": REPO},
        },
        "base": {"ref": "main"},
        "labels": [{"name": UPDATE.name}, {"name": PATCH.name}],
    }
    pr.update(overrides)
    return pr


class FakeGh:
    def __init__(self, pr):
        self.pr = pr
        self.calls = []

    def __call__(self, args):
        self.calls.append(list(args))
        return json.dumps(self.pr).encode()


class TestMain(unittest.TestCase):
    def run_main(self, gh, rules):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "github_output"
            argv = [
                "--repo",
                REPO,
                "--pr",
                "7",
                "--base",
                "main",
                "--rules",
                rules,
                "--output",
                str(output),
            ]
            with patch.object(github, "run_gh", gh), redirect_stdout(io.StringIO()):
                code = lane_main.main(argv)
            with output.open(encoding="utf-8") as handle:
                return code, handle.read()

    def test_a_matching_update_pull_request_takes_the_fast_lane(self):
        self.assertEqual(
            self.run_main(FakeGh(pull_request()), RULES), (0, "fast_lane=true\n")
        )

    def test_without_rules_nothing_is_read_and_the_full_pipeline_runs(self):
        gh = FakeGh(pull_request())
        self.assertEqual(self.run_main(gh, rules=""), (0, "fast_lane=false\n"))
        self.assertEqual(gh.calls, [])

    def test_a_pull_request_the_merger_would_refuse_keeps_the_deploy_matrix(self):
        for pr in (
            pull_request(draft=True),
            pull_request(base={"ref": "release"}),
            pull_request(
                head={"ref": "feature/x", "repo": {"full_name": REPO}},
            ),
            pull_request(
                head={"ref": "update/x", "repo": {"full_name": "fork/core"}},
            ),
        ):
            with self.subTest(pr=pr):
                self.assertEqual(
                    self.run_main(FakeGh(pr), RULES), (0, "fast_lane=false\n")
                )

    def test_a_human_pull_request_with_the_labels_keeps_the_deploy_matrix(self):
        human = pull_request(user={"login": "octocat"})
        self.assertEqual(self.run_main(FakeGh(human), RULES), (0, "fast_lane=false\n"))

    def test_invalid_rules_fall_back_to_the_full_pipeline(self):
        gh = FakeGh(pull_request())
        self.assertEqual(self.run_main(gh, rules="not json"), (0, "fast_lane=false\n"))
        self.assertEqual(gh.calls, [])


if __name__ == "__main__":
    unittest.main()
