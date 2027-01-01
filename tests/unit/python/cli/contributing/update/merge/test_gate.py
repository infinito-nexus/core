# covers: cli/contributing/update/merge/gate.py utils/roles/mapping.py
from __future__ import annotations

import unittest

from cli.contributing.update.label import UPDATE
from cli.contributing.update.merge import gate
from utils.roles.mapping import ROLE_FILE_META_SERVICES

REPO = "infinito-nexus/core"


def pull_request(**overrides):
    pr = {
        "draft": False,
        "user": {"login": "dependabot[bot]"},
        "head": {"ref": "dependabot/npm/left-pad-1.3.0", "repo": {"full_name": REPO}},
        "base": {"ref": "main"},
        "labels": [{"name": UPDATE.name}],
    }
    pr.update(overrides)
    return pr


def check(**overrides):
    run = {
        "name": "🧹 Lint",
        "status": "completed",
        "conclusion": "success",
        "details_url": "https://github.example/o/r/actions/runs/1/job/2",
    }
    run.update(overrides)
    return run


class TestPullRequestRefusals(unittest.TestCase):
    def test_an_update_bot_pull_request_passes(self):
        self.assertEqual(gate.pull_request_refusals(pull_request(), REPO, "main"), [])

    def test_a_bot_outside_its_branch_prefix_is_refused(self):
        head = {"ref": "update/sneaky", "repo": {"full_name": REPO}}
        self.assertEqual(
            gate.pull_request_refusals(pull_request(head=head), REPO, "main"),
            ["branch update/sneaky lacks the dependabot/ prefix of dependabot[bot]"],
        )

    def test_a_head_in_another_repository_is_refused(self):
        head = {"ref": "dependabot/npm/x", "repo": {"full_name": "fork/core"}}
        refusals = gate.pull_request_refusals(pull_request(head=head), REPO, "main")
        self.assertEqual(
            refusals, [f"head branch dependabot/npm/x lives outside {REPO}"]
        )

    def test_a_deleted_head_repository_is_refused(self):
        head = {"ref": "dependabot/npm/x", "repo": None}
        refusals = gate.pull_request_refusals(pull_request(head=head), REPO, "main")
        self.assertEqual(len(refusals), 1)

    def test_a_draft_is_refused(self):
        refusals = gate.pull_request_refusals(pull_request(draft=True), REPO, "main")
        self.assertEqual(refusals, ["pull request is a draft"])

    def test_another_base_branch_is_refused(self):
        base = {"ref": "release"}
        refusals = gate.pull_request_refusals(pull_request(base=base), REPO, "main")
        self.assertEqual(refusals, ["base branch is release, not main"])


class TestPushRefusals(unittest.TestCase):
    SHA = "d" * 40
    BOT = "dependabot[bot]"

    def refusals(self, *pushes, first="branch_creation"):
        kinds = [first, *["push"] * len(pushes)]
        recorded = [
            {"activity_type": kind, "actor": actor, "after": after}
            for kind, (actor, after) in zip(kinds, pushes, strict=False)
        ]
        return gate.push_refusals(recorded, self.BOT, self.SHA)

    def test_a_branch_only_the_bot_pushed_to_passes(self):
        self.assertEqual(self.refusals((self.BOT, "e" * 40), (self.BOT, self.SHA)), [])

    def test_an_earlier_push_of_somebody_else_is_refused(self):
        self.assertEqual(
            self.refusals(("octocat", "e" * 40), (self.BOT, self.SHA)),
            [f"octocat pushed to the branch of {self.BOT}"],
        )

    def test_every_other_account_is_named_once_also_a_deleted_one(self):
        self.assertEqual(
            self.refusals(
                (None, "e" * 40), ("octocat", "f" * 40), ("octocat", self.SHA)
            ),
            [
                f"None pushed to the branch of {self.BOT}",
                f"octocat pushed to the branch of {self.BOT}",
            ],
        )

    def test_a_record_that_starts_after_the_creation_is_refused(self):
        self.assertEqual(
            self.refusals((self.BOT, self.SHA), first="push"),
            ["the creation of the branch is not recorded"],
        )

    def test_an_empty_record_is_refused(self):
        self.assertEqual(len(self.refusals()), 2)

    def test_a_head_without_a_recorded_push_is_refused(self):
        self.assertEqual(
            self.refusals((self.BOT, "e" * 40)),
            [f"no recorded push put {self.SHA} on the branch"],
        )


class TestAncestryRefusals(unittest.TestCase):
    HEAD = "d" * 40
    UPDATE = "e" * 40
    OTHER = "c" * 40
    MAIN = "f" * 40

    def refusals(self, *commits, total=None):
        listed = [
            {
                "sha": sha,
                "parents": list(parents),
                "total": len(commits) if total is None else total,
            }
            for sha, *parents in commits
        ]
        return gate.ancestry_refusals(listed, self.HEAD, "main")

    def test_a_merge_of_the_default_branch_passes(self):
        self.assertEqual(
            self.refusals(
                (self.UPDATE, self.MAIN), (self.HEAD, self.UPDATE, self.MAIN)
            ),
            [],
        )

    def test_a_merge_of_another_branch_below_the_head_is_refused(self):
        merged = "b" * 40
        self.assertEqual(
            self.refusals(
                (self.UPDATE, self.MAIN),
                (self.OTHER, self.MAIN),
                (merged, self.UPDATE, self.OTHER),
                (self.HEAD, merged, self.MAIN),
            ),
            [f"merge commit {merged} brings in {self.OTHER}, no commit of main"],
        )

    def test_an_incomplete_list_is_refused(self):
        incomplete = [f"the commits {self.HEAD} adds to main are not listed completely"]
        self.assertEqual(self.refusals(), incomplete)
        self.assertEqual(self.refusals((self.UPDATE, self.MAIN)), incomplete)
        self.assertEqual(
            self.refusals((self.HEAD, self.UPDATE, self.OTHER), total=3), incomplete
        )


class TestCheckRefusals(unittest.TestCase):
    def test_skipped_and_neutral_count_as_green(self):
        runs = [check(conclusion="skipped"), check(conclusion="neutral")]
        self.assertEqual(gate.check_refusals(runs, [], own_run_id=9), [])

    def test_a_check_without_a_conclusion_refuses(self):
        runs = [check(status="in_progress", conclusion=None)]
        self.assertEqual(
            gate.check_refusals(runs, [], own_run_id=9),
            ["check 🧹 Lint is in_progress"],
        )

    def test_a_concluded_check_left_in_progress_counts_by_its_conclusion(self):
        runs = [check(status="in_progress", conclusion="success")]
        self.assertEqual(gate.check_refusals(runs, [], own_run_id=9), [])

    def test_no_check_run_at_all_refuses(self):
        self.assertEqual(
            gate.check_refusals([], [], own_run_id=9),
            ["no check run on the head commit"],
        )

    def test_only_the_own_run_left_refuses(self):
        own = check(details_url="https://github.example/o/r/actions/runs/9/job/3")
        self.assertEqual(
            gate.check_refusals([own], [], own_run_id=9),
            ["no check run on the head commit"],
        )

    def test_a_pending_status_refuses(self):
        statuses = [{"context": "ci/external", "state": "pending"}]
        self.assertEqual(
            gate.check_refusals([check()], statuses, own_run_id=9),
            ["status ci/external is pending"],
        )


class TestRoles(unittest.TestCase):
    def test_changed_roles_reads_the_role_directory(self):
        paths = [
            f"roles/web-app-nextcloud/{ROLE_FILE_META_SERVICES}",
            f"roles/sys-lint/{ROLE_FILE_META_SERVICES}",
            "roles/web-app-gitea/tests/unit/python/test_a.py",
            "pyproject.toml",
            "docs/roles/web-app-matomo.md",
        ]
        self.assertEqual(gate.changed_roles(paths), {"web-app-nextcloud", "sys-lint"})

    def test_deployed_roles_unions_the_role_column(self):
        first = "role,seconds\nweb-app-nextcloud,3.0\nsvc-db-postgres,1.0\n"
        second = "round,role,seconds\n1,web-app-matomo,2.0\n1,,0.5\n"
        self.assertEqual(
            gate.deployed_roles([first, second]),
            {"web-app-nextcloud", "svc-db-postgres", "web-app-matomo"},
        )

    def test_a_csv_without_a_role_column_proves_nothing(self):
        self.assertEqual(gate.deployed_roles(["name,seconds\nweb-app-x,1\n"]), set())

    def test_no_changed_role_needs_no_proof(self):
        self.assertEqual(gate.role_refusals(set(), []), [])

    def test_every_missing_role_is_named(self):
        csv_text = "role,seconds\nweb-app-nextcloud,1.0\n"
        self.assertEqual(
            gate.role_refusals(
                {"web-app-nextcloud", "web-app-a", "web-app-b"}, [csv_text]
            ),
            [
                "role web-app-a changed, but no deploy row ran it",
                "role web-app-b changed, but no deploy row ran it",
            ],
        )


if __name__ == "__main__":
    unittest.main()
