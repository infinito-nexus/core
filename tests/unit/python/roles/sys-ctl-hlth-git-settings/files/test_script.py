import unittest

from ._github_state import (
    EXPECTED,
    RULES,
    SCOPE,
    FakeApi,
    content,
    findings,
    git_core,
    git_github,
    parse_yaml,
    responses,
    script,
)


class TestDrift(unittest.TestCase):
    def test_one_event_per_differing_field(self):
        events = script.drift(
            SCOPE,
            "actions",
            {"enabled": True, "x": "a"},
            {"enabled": False, "x": "a", "y": "b"},
        )
        self.assertEqual(
            events,
            [
                {
                    "gs_kind": "drift",
                    "gs_scope": SCOPE,
                    "gs_check": "actions",
                    "gs_field": "enabled",
                    "gs_expected": "true",
                    "gs_actual": "false",
                }
            ],
        )

    def test_extra_reports_added_and_removed_fields(self):
        events = script.drift(
            SCOPE, "collaborators", {"bob": "write"}, {"mallory": "admin"}, extra=True
        )
        self.assertEqual(
            [
                (event["gs_field"], event["gs_expected"], event["gs_actual"])
                for event in events
            ],
            [("bob", "write", "absent"), ("mallory", "absent", "admin")],
        )

    def test_values_are_truncated(self):
        events = script.drift(SCOPE, "c", {"f": "a"}, {"f": "x" * 1000})
        self.assertEqual(len(events[0]["gs_actual"]), script.MAX_VALUE)


class TestProtection(unittest.TestCase):
    def test_rulesets_alone(self):
        self.assertEqual(
            git_github.effective_protection(None, RULES),
            EXPECTED["repositories"]["r"]["branch_protection"],
        )

    def test_no_protection_at_all(self):
        self.assertEqual(
            git_github.effective_protection(None, []),
            {
                "required_signatures": False,
                "required_approving_review_count": 0,
                "require_code_owner_review": False,
                "dismiss_stale_reviews": False,
                "force_push_blocked": False,
                "deletion_blocked": False,
            },
        )

    def test_classic_protection(self):
        classic = {
            "required_signatures": {"enabled": True},
            "required_pull_request_reviews": {
                "required_approving_review_count": 1,
                "require_code_owner_reviews": True,
            },
            "allow_force_pushes": {"enabled": True},
            "allow_deletions": {"enabled": False},
        }
        protection = git_github.effective_protection(classic, [])
        self.assertTrue(protection["required_signatures"])
        self.assertEqual(protection["required_approving_review_count"], 1)
        self.assertFalse(protection["force_push_blocked"])
        self.assertTrue(protection["deletion_blocked"])

    def test_stricter_of_both_counts(self):
        classic = {
            "required_pull_request_reviews": {"required_approving_review_count": 3}
        }
        self.assertEqual(
            git_github.effective_protection(classic, RULES)[
                "required_approving_review_count"
            ],
            3,
        )


class TestPullRequestTarget(unittest.TestCase):
    def test_triggers(self):
        for workflow in (
            "on:\n  pull_request_target:\n    types: [opened]\n",
            "on:\n  - push\n  - pull_request_target\n",
            "on: [push, pull_request_target]\n",
            "'on': pull_request_target\n",
        ):
            self.assertTrue(git_core.uses_pull_request_target(workflow), workflow)

    def test_mentions_are_not_triggers(self):
        for workflow in (
            "on:\n  pull_request:\n# pull_request_target:\n",
            "jobs:\n  a:\n    if: ${{ github.event_name == 'pull_request_target' }}\n",
            "env:\n  TARGET_EVENT: pull_request_target\n",
        ):
            self.assertFalse(git_core.uses_pull_request_target(workflow), workflow)


class TestRun(unittest.TestCase):
    def test_matching_state_has_no_findings(self):
        events = script.run(FakeApi(responses()), git_github, EXPECTED)
        self.assertEqual(
            events,
            [
                {
                    "gs_kind": "run",
                    "gs_provider": "github",
                    "gs_scope": "o",
                    "gs_drift": "0",
                    "gs_errors": "0",
                    "gs_unsupported": "0",
                }
            ],
        )

    def test_every_drift_is_reported(self):
        events = findings(
            responses(
                **{
                    "/orgs/o/members?role=admin&per_page=100": [
                        {"login": "alice"},
                        {"login": "mallory"},
                    ],
                    "/repos/o/r/rules/branches/main?per_page=100": RULES[:2],
                    "/repos/o/r/collaborators?affiliation=direct&per_page=100": [
                        {"login": "bob", "role_name": "admin"}
                    ],
                    "/repos/o/r/keys?per_page=100": [
                        {"id": 8, "title": "deploy", "read_only": False}
                    ],
                    "/repos/o/r/actions/permissions/workflow": {
                        "default_workflow_permissions": "write"
                    },
                    "/repos/o/r/contents/.github/workflows?ref=main": [
                        {
                            "type": "file",
                            "name": "entry-cancel-superseded.yml",
                            "path": ".github/workflows/entry-cancel-superseded.yml",
                        },
                        {
                            "type": "file",
                            "name": "call-lint.yml",
                            "path": ".github/workflows/call-lint.yml",
                        },
                    ],
                    "/repos/o/r/contents/.github/workflows/call-lint.yml?ref=main": content(
                        "on: pull_request_target\n"
                    ),
                    "/repos/o/r/secret-scanning/alerts?state=open&per_page=100": [
                        {"number": 1}
                    ],
                    "/repos/o/r/dependabot/alerts?state=open&per_page=100": [
                        {"number": 1},
                        {"number": 2},
                    ],
                }
            )
        )
        self.assertEqual(
            sorted(
                (event["gs_check"], event["gs_field"], event["gs_actual"])
                for event in events
            ),
            sorted(
                [
                    ("owners", "mallory", "owner"),
                    ("branch_protection", "required_signatures", "false"),
                    ("branch_protection", "required_approving_review_count", "0"),
                    ("branch_protection", "require_code_owner_review", "false"),
                    ("branch_protection", "dismiss_stale_reviews", "false"),
                    ("collaborators", "bob", "admin"),
                    ("deploy_keys", "7", "absent"),
                    ("deploy_keys", "8", "deploy (read-write)"),
                    ("actions", "default_workflow_permissions", "write"),
                    (
                        "pull_request_target",
                        ".github/workflows/call-lint.yml",
                        "present",
                    ),
                    ("secret_scanning", "open_alerts", "1"),
                    ("dependabot", "open_alerts", "2"),
                ]
            ),
        )

    def test_failed_check_is_an_error_not_no_drift(self):
        events = script.run(
            FakeApi(
                responses(
                    **{
                        "/repos/o/r/collaborators?affiliation=direct&per_page=100": script.CheckError(
                            "HTTP 403: rate limit exceeded"
                        )
                    }
                )
            ),
            git_github,
            EXPECTED,
        )
        self.assertIn(
            {
                "gs_kind": "error",
                "gs_scope": SCOPE,
                "gs_check": "collaborators",
                "gs_reason": "HTTP 403: rate limit exceeded",
            },
            events,
        )
        self.assertEqual(
            events[-1],
            {
                "gs_kind": "run",
                "gs_provider": "github",
                "gs_scope": "o",
                "gs_drift": "0",
                "gs_errors": "1",
                "gs_unsupported": "0",
            },
        )

    def test_unreachable_repository_is_one_error(self):
        events = findings(
            responses(**{"/repos/o/r": script.CheckError("HTTP 401: Bad credentials")})
        )
        self.assertEqual(
            events,
            [
                {
                    "gs_kind": "error",
                    "gs_scope": SCOPE,
                    "gs_check": "repository",
                    "gs_reason": "HTTP 401: Bad credentials",
                }
            ],
        )

    def test_empty_token(self):
        api = FakeApi({})
        api.token = ""
        self.assertEqual(script.run(api, git_github, EXPECTED)[0]["gs_check"], "token")


class FakeAdapter:
    NAME = "forge"

    @staticmethod
    def owners(api, org):
        return ["alice"]

    @staticmethod
    def default_branch(api, scope):
        return "main"

    @staticmethod
    def collectors(api, scope, branch):
        return {
            "branch_protection": lambda: {
                "required_signatures": git_core.UNSUPPORTED,
                "required_approving_review_count": 1,
            },
            "actions": git_core.UNSUPPORTED,
        }


class TestUnsupported(unittest.TestCase):
    def test_unsupported_settings_are_reported_and_never_drift(self):
        expected = {
            "organization": "o",
            "owners": ["alice"],
            "repositories": {
                "r": {
                    "branch_protection": {
                        "required_signatures": True,
                        "required_approving_review_count": 2,
                    },
                    "actions": {"enabled": True},
                }
            },
        }
        events = script.run(FakeApi({}), FakeAdapter, expected)
        kinds = [
            (e["gs_kind"], e.get("gs_check"), e.get("gs_field")) for e in events[:-1]
        ]
        self.assertIn(
            ("unsupported", "branch_protection", "required_signatures"), kinds
        )
        self.assertIn(("unsupported", "actions", "*"), kinds)
        self.assertIn(
            ("drift", "branch_protection", "required_approving_review_count"), kinds
        )
        self.assertNotIn(("drift", "branch_protection", "required_signatures"), kinds)
        self.assertEqual(events[-1]["gs_unsupported"], "2")
        self.assertEqual(events[-1]["gs_provider"], "forge")


class TestYaml(unittest.TestCase):
    def test_round_trip_quotes_what_yaml_would_reinterpret(self):
        value = {
            "a": [
                "dependabot[bot]",
                "123",
                "true",
                "on",
                ".github/workflows/call-lint.yml",
                "plain",
            ],
            "b": {},
            "c": [],
            "d": 0,
            "e": False,
            "f": [{"id": 1, "title": "k: v"}],
            "1": "x",
        }
        self.assertEqual(parse_yaml("\n".join(script.to_yaml(value))), value)


if __name__ == "__main__":
    unittest.main()
