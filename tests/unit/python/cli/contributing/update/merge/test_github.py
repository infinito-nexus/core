# covers: cli/contributing/update/merge/github.py utils/roles/mapping.py
from __future__ import annotations

import io
import json
import os
import unittest
import zipfile
from unittest.mock import Mock, patch

from cli.contributing.update.merge import github
from utils.roles.mapping import ROLE_FILE_META_MAIN

REPO = "infinito-nexus/core"
SHA = "b" * 40


def lines(*objects):
    return "\n".join(json.dumps(item) for item in objects).encode()


def archive(members):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zipped:
        for name, data in members.items():
            zipped.writestr(name, data)
    return buffer.getvalue()


class TestReads(unittest.TestCase):
    def test_items_paginates_and_parses_one_object_per_line(self):
        gh = Mock(return_value=lines({"a": 1}, {"a": 2}) + b"\n")
        self.assertEqual(github.items(gh, "repos/x", ".[]"), [{"a": 1}, {"a": 2}])
        gh.assert_called_once_with(["api", "--paginate", "repos/x", "--jq", ".[]"])

    def test_a_line_separator_inside_a_text_does_not_split_an_object(self):
        gh = Mock(return_value='{"body": "a\u0085b\u2028c"}\n'.encode())
        self.assertEqual(
            github.items(gh, "repos/x", ".[]"), [{"body": "a\u0085b\u2028c"}]
        )

    def test_open_pull_requests_drop_closed_ones_and_other_heads(self):
        prs = [
            {"number": 1, "state": "open", "head": {"sha": SHA}},
            {"number": 2, "state": "closed", "head": {"sha": SHA}},
            {"number": 3, "state": "open", "head": {"sha": "c" * 40}},
        ]
        gh = Mock(return_value=lines(*prs))
        found = github.open_pull_requests(gh, REPO, SHA)
        self.assertEqual([pr["number"] for pr in found], [1])

    def test_pushes_ask_for_the_quoted_branch_and_drop_deletions(self):
        created = {"activity_type": "branch_creation", "actor": "bot", "after": SHA}
        deleted = {"activity_type": "branch_deletion", "actor": "me", "after": "0" * 40}
        gh = Mock(return_value=lines(created, deleted))
        self.assertEqual(github.pushes(gh, REPO, "update/a&b"), [created])
        path = gh.call_args.args[0][2]
        self.assertEqual(
            path,
            f"repos/{REPO}/activity?ref=refs/heads/update/a%26b&per_page=100",
        )

    def test_changed_paths_keep_the_old_name_of_a_rename(self):
        files = [
            {
                "filename": f"roles/web-app-new/{ROLE_FILE_META_MAIN}",
                "previous_filename": f"roles/web-app-old/{ROLE_FILE_META_MAIN}",
            },
            {"filename": "pyproject.toml", "previous_filename": None},
        ]
        gh = Mock(return_value=lines(*files))
        self.assertEqual(
            github.changed_paths(gh, REPO, 5),
            [
                f"roles/web-app-new/{ROLE_FILE_META_MAIN}",
                f"roles/web-app-old/{ROLE_FILE_META_MAIN}",
                "pyproject.toml",
            ],
        )


class TestRunners(unittest.TestCase):
    def run_with(self, runner):
        done = Mock(stdout=b"out")
        with (
            patch.dict(os.environ, {"GH_TOKEN": "app"}),
            patch.object(github.subprocess, "run", return_value=done) as run,
        ):
            self.assertEqual(runner(["api", "x"]), b"out")
        return run.call_args

    def test_a_token_runner_authenticates_with_its_own_token(self):
        call = self.run_with(github.token_gh("runs"))
        self.assertEqual(call.args[0], ["gh", "api", "x"])
        self.assertEqual(call.kwargs["env"]["GH_TOKEN"], "runs")

    def test_the_plain_runner_keeps_the_environment_token(self):
        self.assertIsNone(self.run_with(github.run_gh).kwargs["env"])


class TestCsvMembers(unittest.TestCase):
    def test_only_csv_members_are_read(self):
        blob = archive({"a.csv": "role\nx\n", "notes.txt": "role\ny\n"})
        self.assertEqual(github.csv_members(blob), ["role\nx\n"])

    def test_an_oversized_member_is_left_out(self):
        big = "role\n" + "x" * (github.MAX_CSV_BYTES + 1)
        blob = archive({"big.csv": big, "small.csv": "role\nx\n"})
        self.assertEqual(github.csv_members(blob), ["role\nx\n"])

    def test_a_traversing_member_name_is_only_read_in_memory(self):
        blob = archive({"../../etc/evil.csv": "role\nx\n"})
        self.assertEqual(github.csv_members(blob), ["role\nx\n"])


class TestRoleRuntimeCsvs(unittest.TestCase):
    def test_only_unexpired_role_runtimes_artifacts_are_downloaded(self):
        artifacts = [
            {
                "id": 1,
                "name": "role-runtimes-web-app-a",
                "expired": False,
                "size_in_bytes": 10,
            },
            {
                "id": 2,
                "name": "role-runtimes-web-app-b",
                "expired": True,
                "size_in_bytes": 10,
            },
            {
                "id": 3,
                "name": "inventory-web-app-a",
                "expired": False,
                "size_in_bytes": 10,
            },
            {
                "id": 4,
                "name": "role-runtimes-web-app-c",
                "expired": False,
                "size_in_bytes": github.MAX_ARTIFACT_BYTES + 1,
            },
        ]
        downloads = []

        def gh(args):
            if args[1] == "--paginate":
                return lines(*artifacts)
            downloads.append(args[1])
            return archive({"r.csv": "role\nweb-app-a\n"})

        self.assertEqual(github.role_runtime_csvs(gh, REPO, 77), ["role\nweb-app-a\n"])
        self.assertEqual(downloads, [f"repos/{REPO}/actions/artifacts/1/zip"])


if __name__ == "__main__":
    unittest.main()
