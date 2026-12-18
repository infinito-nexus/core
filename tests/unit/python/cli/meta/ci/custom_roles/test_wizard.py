# covers: ansible.cfg meta/categories.yml meta/distros.yml
from __future__ import annotations

import contextlib
import io
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from cli.meta.ci.custom_roles import wizard
from cli.meta.ci.custom_roles.declaration import (
    CLIENT_ID_NAME,
    DECLARATION_NAME,
    ENVIRONMENT,
    PRIVATE_KEY_NAME,
    DeclarationError,
)
from utils.cache.yaml import load_yaml_str

REPO = "infinito-nexus/core"
APP = "acme-private-custom-roles"
CLIENT_ID = "Iv23liSECRETCLIENT"
OWNER_URL = (
    "https://github.com/acme-private"  # nocheck: url - fixture owner, never fetched
)
PEM = "-----BEGIN RSA PRIVATE KEY-----\nSECRETKEYBODY\n-----END RSA PRIVATE KEY-----\n"
POLICIES = f"/repos/{REPO}/environments/{ENVIRONMENT}/deployment-branch-policies"
FRESH = {
    "logged_in": True,
    "permissions": {"contents": "read", "metadata": "read"},
    "installation": "42 selected",
    "covered": "acme-private/landing-role",
    "policies": "",
    "stored": "",
    "role": "admin",
}


class FakeGh:
    def __init__(
        self,
        logged_in: bool,
        permissions: dict,
        installation: str,
        covered: str,
        policies: str,
        stored: str,
        role: str,
        failing: frozenset[tuple[str, str]] = frozenset(),
    ):
        self.failing = failing
        self.logged_in = logged_in
        self.permissions = permissions
        self.installation = installation
        self.covered = covered
        self.policies = policies
        self.stored_names = stored
        self.role = role
        self.calls: list[tuple[list[str], str | None]] = []

    def __call__(self, args, stdin):
        self.calls.append((list(args), stdin))
        stdout, code = "", 0
        if tuple(args[:2]) in self.failing:
            code = 1
        elif args[:2] == ["auth", "status"]:
            code = 0 if self.logged_in else 1
        elif args[:2] == ["api", f"/apps/{APP}"]:
            if self.permissions == {}:
                code = 1
            else:
                stdout = json.dumps(self.permissions)
        elif args[:2] == ["api", "/users/acme-private"]:
            stdout = "Organization\n"
        elif args[:2] == ["api", "/user/installations"]:
            stdout = f"{self.installation}\n"
        elif args[:2] == ["api", "/user/installations/42/repositories"]:
            stdout = f"{self.covered}\n"
        elif args[:2] == ["api", "/user"]:
            stdout = "operator\n"
        elif args[:2] == ["api", "/users/operator"]:
            stdout = "1001\n"
        elif args[:2] == ["api", "/user/memberships/orgs/acme-private"]:
            stdout = f"{self.role}\n"
        elif args[:2] == ["api", POLICIES]:
            stdout = self.policies
        elif args[:2] == ["secret", "list"]:
            stdout = self.stored_names
        return subprocess.CompletedProcess(["gh", *args], code, stdout, "")

    def matching(self, *prefix: str):
        return [call for call in self.calls if call[0][: len(prefix)] == list(prefix)]


def answers(*values: str):
    queue = list(values)
    return lambda _prompt: queue.pop(0)


class TestSetup(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.roles = Path(scratch.name) / "roles"
        self.roles.mkdir()
        self.pem = Path(scratch.name) / "app.pem"
        self.pem.write_text(PEM, encoding="utf-8")

    def role_answers(self) -> tuple[str, ...]:
        return ("web-app-cst-landing", "acme-private/landing-role", "v1.2.3", "", "")

    def run_setup(self, gh: FakeGh, secret: str, *values: str) -> tuple[int, str]:
        with contextlib.redirect_stdout(io.StringIO()) as out:
            code = wizard.run(
                REPO, APP, answers(*values), answers(secret), gh, self.roles
            )
        return code, out.getvalue()

    def assert_no_secret_in_argv_or_output(self, gh: FakeGh, shown: str) -> None:
        for secret in (CLIENT_ID, "SECRETKEYBODY", OWNER_URL):
            self.assertNotIn(secret, shown)
            for argv, _stdin in gh.calls:
                self.assertFalse(any(secret in arg for arg in argv), argv)

    def test_first_run_protects_the_environment_and_stores_secrets_on_stdin(self):
        gh = FakeGh(**FRESH)
        code, shown = self.run_setup(
            gh, CLIENT_ID, *self.role_answers(), "", "", str(self.pem)
        )
        self.assertEqual(0, code, shown)
        [(_argv, payload)] = gh.matching("api", "--method", "PUT")
        environment = json.loads(payload)
        self.assertEqual([{"type": "User", "id": 1001}], environment["reviewers"])
        self.assertEqual(
            {"protected_branches": False, "custom_branch_policies": True},
            environment["deployment_branch_policy"],
        )
        [(argv, _)] = gh.matching("api", "--method", "POST", POLICIES)
        self.assertIn("name=main", argv)
        stored = {
            argv[2]: (argv[3:], stdin) for argv, stdin in gh.matching("secret", "set")
        }
        self.assertEqual(
            {CLIENT_ID_NAME, PRIVATE_KEY_NAME, DECLARATION_NAME}, set(stored)
        )
        for flags, _stdin in stored.values():
            self.assertEqual(["--env", ENVIRONMENT, "--repo", REPO], flags)
        self.assertEqual(CLIENT_ID, stored[CLIENT_ID_NAME][1])
        self.assertEqual(PEM, stored[PRIVATE_KEY_NAME][1])
        self.assertEqual(
            {
                "applications": {
                    "web-app-cst-landing": {
                        "custom": True,
                        "source": {
                            "url": "https://github.com/acme-private/landing-role.git",
                            "version": "v1.2.3",
                            "path": "web-app-cst-landing",
                        },
                    }
                }
            },
            load_yaml_str(stored[DECLARATION_NAME][1]),
        )
        self.assert_no_secret_in_argv_or_output(gh, shown)

    def test_rerun_keeps_stored_credentials_and_adds_no_policy_twice(self):
        gh = FakeGh(
            **{
                **FRESH,
                "policies": "8 branch main\n",
                "stored": f"{CLIENT_ID_NAME}\n{PRIVATE_KEY_NAME}\n{DECLARATION_NAME}\n",
            }
        )
        code, shown = self.run_setup(gh, "", *self.role_answers(), "", "", "")
        self.assertEqual(0, code, shown)
        self.assertEqual([], gh.matching("api", "--method", "POST"))
        self.assertEqual(
            [DECLARATION_NAME], [argv[2] for argv, _ in gh.matching("secret", "set")]
        )

    def test_a_tag_policy_is_deleted_and_its_name_gets_the_branch_policy(self):
        gh = FakeGh(**{**FRESH, "policies": "7 tag main\n8 branch release\n"})
        code, shown = self.run_setup(
            gh, CLIENT_ID, *self.role_answers(), "", "", str(self.pem)
        )
        self.assertEqual(0, code, shown)
        [(argv, _)] = gh.matching("api", "--method", "POST", POLICIES)
        self.assertIn("name=main", argv)
        self.assertIn("type=branch", argv)
        self.assertEqual(
            [["api", "--method", "DELETE", f"{POLICIES}/7"]],
            [argv for argv, _ in gh.matching("api", "--method", "DELETE")],
        )
        self.assertIn("tag:main", shown)

    def test_an_installation_listed_for_a_non_admin_member_is_confirmed(self):
        for answer, expected in (("n", 1), ("y", 0)):
            gh = FakeGh(**{**FRESH, "role": "member"})
            values = (*self.role_answers(), answer, "", "", str(self.pem))
            with self.subTest(answer=answer):
                code, shown = self.run_setup(gh, CLIENT_ID, *values)
                self.assertEqual(expected, code, shown)
                self.assertIn("gh cannot prove the full scope", shown)
                self.assertEqual(
                    expected == 0, bool(gh.matching("secret", "set")), shown
                )

    def test_missing_app_offers_a_read_only_registration_without_webhook(self):
        gh = FakeGh(**{**FRESH, "permissions": {}})
        code, shown = self.run_setup(gh, CLIENT_ID, *self.role_answers(), "")
        self.assertEqual(1, code)
        [url] = [word for word in shown.split() if "/settings/apps/new?" in word]
        parts = urlsplit(url)
        self.assertEqual("/organizations/acme-private/settings/apps/new", parts.path)
        query = parse_qs(parts.query)
        self.assertEqual(["read"], query["contents"])
        self.assertEqual(["false"], query["webhook_active"])
        self.assertEqual(["false"], query["public"])
        self.assertFalse(
            set(query)
            - {"name", "description", "url", "public", "webhook_active", "contents"}
        )
        self.assertEqual([], gh.matching("secret", "set"))

    def test_an_app_with_more_than_contents_read_is_refused(self):
        gh = FakeGh(
            **{
                **FRESH,
                "permissions": {
                    "contents": "write",
                    "metadata": "read",
                    "issues": "write",
                },
            }
        )
        code, _shown = self.run_setup(gh, CLIENT_ID, *self.role_answers())
        self.assertEqual(1, code)
        self.assertEqual([], gh.matching("api", "--method"))
        self.assertEqual([], gh.matching("secret", "set"))

    def test_an_installation_on_every_repository_stops_on_no(self):
        gh = FakeGh(**{**FRESH, "installation": "42 all"})
        code, shown = self.run_setup(gh, CLIENT_ID, *self.role_answers(), "n")
        self.assertEqual(1, code)
        self.assertIn(f"https://github.com/apps/{APP}/installations/new", shown)
        self.assertEqual([], gh.matching("api", "--method"))
        self.assertEqual([], gh.matching("secret", "set"))

    def test_an_uncovered_repository_stops_on_no(self):
        gh = FakeGh(**{**FRESH, "covered": "acme-private/other"})
        code, shown = self.run_setup(gh, CLIENT_ID, *self.role_answers(), "n")
        self.assertEqual(1, code)
        self.assertIn("acme-private/landing-role", shown)
        self.assertEqual([], gh.matching("secret", "set"))

    def test_an_installation_on_an_extra_repository_stops_on_no(self):
        gh = FakeGh(
            **{**FRESH, "covered": "acme-private/landing-role\nacme-private/extra"}
        )
        code, shown = self.run_setup(gh, CLIENT_ID, *self.role_answers(), "n")
        self.assertEqual(1, code)
        self.assertIn("acme-private/extra", shown)
        self.assertEqual([], gh.matching("secret", "set"))

    def test_an_unlistable_installation_is_asked_for_and_stops_on_no(self):
        gh = FakeGh(
            **FRESH, failing=frozenset({("api", "/user/installations/42/repositories")})
        )
        code, shown = self.run_setup(gh, CLIENT_ID, *self.role_answers(), "n")
        self.assertEqual(1, code)
        self.assertNotIn("not installed on", shown)
        self.assertIn("gh cannot prove the full scope", shown)
        self.assertEqual([], gh.matching("api", "--method"))
        self.assertEqual([], gh.matching("secret", "set"))

    def test_a_known_violation_survives_a_failed_repository_listing(self):
        for installations, unlistable in (
            ("42 all", "42"),
            ("41 selected\n42 all", "41"),
        ):
            gh = FakeGh(
                **{**FRESH, "installation": installations},
                failing=frozenset(
                    {("api", f"/user/installations/{unlistable}/repositories")}
                ),
            )
            with self.subTest(installations=installations, unlistable=unlistable):
                code, shown = self.run_setup(gh, CLIENT_ID, *self.role_answers(), "n")
                self.assertEqual(1, code)
                self.assertIn("installation 42 reaches every repository", shown)
                self.assertNotIn("gh cannot prove the full scope", shown)
                self.assertEqual([], gh.matching("api", "--method"))
                self.assertEqual([], gh.matching("secret", "set"))

    def test_an_unlistable_branch_policy_adds_no_pattern(self):
        gh = FakeGh(**FRESH, failing=frozenset({("api", POLICIES)}))
        code, _shown = self.run_setup(gh, CLIENT_ID, *self.role_answers(), "", "")
        self.assertEqual(1, code)
        self.assertEqual([], gh.matching("api", "--method", "POST"))
        self.assertEqual([], gh.matching("secret", "set"))

    def test_unlistable_secrets_store_nothing(self):
        gh = FakeGh(**FRESH, failing=frozenset({("secret", "list")}))
        code, _shown = self.run_setup(gh, CLIENT_ID, *self.role_answers(), "", "")
        self.assertEqual(1, code)
        self.assertEqual([], gh.matching("secret", "set"))

    def test_a_repeated_role_is_asked_again_and_keeps_the_first_entry(self):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            entries = wizard.collect_entries(
                answers(
                    "web-app-cst-landing",
                    "acme/first",
                    "v1",
                    "",
                    "web-app-cst-landing",
                    "",
                )
            )
        self.assertIn("already declared", out.getvalue())
        self.assertEqual(
            [
                {
                    "role": "web-app-cst-landing",
                    "url": "https://github.com/acme/first.git",
                    "version": "v1",
                    "path": "web-app-cst-landing",
                }
            ],
            entries,
        )

    def test_a_name_without_a_category_is_asked_again_and_a_normal_name_kept(self):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            entries = wizard.collect_entries(
                answers("landing", "web-app-landing", "acme/first", "v1", "", "")
            )
        self.assertIn("landing: 'landing' starts with no role category", out.getvalue())
        self.assertEqual(["web-app-landing"], [entry["role"] for entry in entries])

    def test_a_file_without_a_private_key_is_refused_without_echoing_it(self):
        self.pem.write_text("SECRETKEYBODY\n", encoding="utf-8")
        gh = FakeGh(**FRESH)
        code, shown = self.run_setup(
            gh, CLIENT_ID, *self.role_answers(), "", "", str(self.pem)
        )
        self.assertEqual(1, code)
        self.assertNotIn("SECRETKEYBODY", shown)
        self.assertEqual([], gh.matching("secret", "set"))

    def test_logged_out_gh_stores_nothing(self):
        gh = FakeGh(**{**FRESH, "logged_in": False})
        code, _shown = self.run_setup(gh, CLIENT_ID)
        self.assertEqual(1, code)
        self.assertEqual([], gh.matching("secret", "set"))

    def test_repository_answers_normalise_to_https_github(self):
        expected = "https://github.com/acme/role.git"
        for answer in (
            "acme/role",
            "acme/role.git",
            "https://github.com/acme/role",  # nocheck: url - fixture repository, never fetched
            f"{expected}",
        ):
            with self.subTest(answer=answer):
                self.assertEqual(expected, wizard.repository_url(answer))
        for answer in ("git@github.com:acme/role.git", "https://gitlab.com/acme/role"):
            with self.subTest(answer=answer), self.assertRaises(DeclarationError):
                wizard.repository_url(answer)


if __name__ == "__main__":
    unittest.main()
