from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import time
import unittest.mock
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import unquote

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa

import cli.contributing.update.apps.__main__ as apps
from cli.contributing.update.apps import api, spec

REPO = "infinito-nexus/core"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048).private_bytes(
    serialization.Encoding.PEM,
    serialization.PrivateFormat.TraditionalOpenSSL,
    serialization.NoEncryption(),
)
TRUNCATED_KEY = b"\n".join([*KEY.splitlines()[:2], KEY.splitlines()[-1]]) + b"\n"
EC_KEY = ec.generate_private_key(ec.SECP256R1()).private_bytes(
    serialization.Encoding.PEM,
    serialization.PrivateFormat.PKCS8,
    serialization.NoEncryption(),
)
NOW = 1_800_000_000.0
OLD = "2026-01-01T00:00:00Z"
ROTATED = "2026-02-01T00:00:00Z"
DELETED = "2026-02-01T00:05:00Z"
LATER = "2027-02-01T00:00:00Z"
UPDATER_ID = "Iv23liUpdater01"
TRANSLATE_ID = "Iv23liTranslate1"
MERGE_ID = "Iv23liMerge0001"
SLUGS = {
    "updater": "infinito-nexus-updater",
    "translate": "infinito-nexus-translator",
    "merge": "infinito-nexus-merger",
}
SLUG_FLAGS = tuple(f"--{role}-slug={slug}" for role, slug in SLUGS.items())
APP_IDS = {"updater": 101, "translate": 102, "merge": 103, "dependabot": 29110}
WRITE = {"contents": "write", "pull_requests": "write", "workflows": "write"}
MARK = spec.KEYS_DELETED_VARIABLE


def stamp(seconds: float) -> str:
    return datetime.fromtimestamp(seconds, UTC).isoformat()


def installation(role: str) -> dict:
    return {
        "id": 900 + APP_IDS[role],
        "app_slug": SLUGS[role],
        "repository_selection": "selected",
        "permissions": WRITE,
    }


def actor(kind: str, ident: int | None, mode: str) -> dict:
    return {"actor_type": kind, "actor_id": ident, "bypass_mode": mode}


class FakeGh:
    def __init__(self) -> None:
        self.calls: list[tuple[list[str], bytes | None]] = []
        self.tick = 0
        self.failures: dict[str, bytes] = {}
        self.environments = {"updater": ["branch:main"], "auto-merge": ["branch:main"]}
        self.secrets: dict[str | None, dict[str, str]] = {
            None: dict.fromkeys(spec.TRANSLATE_NAMES, OLD),
            "updater": dict.fromkeys(spec.UPDATER_NAMES, ROTATED),
            "auto-merge": dict.fromkeys(spec.MERGE_NAMES, OLD),
        }
        self.variables: dict[str, dict[str, str]] = {"updater": {MARK: DELETED}}
        self.apps = {SLUGS.get(role, role): ident for role, ident in APP_IDS.items()}
        self.installations = [installation(role) for role in SLUGS]
        self.rulesets = {
            1: {
                "id": 1,
                "name": "Update branches",
                "target": "branch",
                "enforcement": "active",
                "conditions": {
                    "ref_name": {"include": sorted(spec.UPDATE_REFS), "exclude": []}
                },
                "rules": [{"type": t} for t in ("creation", "update", "deletion")],
                "bypass_actors": [
                    actor("RepositoryRole", 5, "always"),
                    actor("Integration", 29110, "always"),
                    actor("Integration", 101, "always"),
                ],
            },
            2: {
                "id": 2,
                "name": "Main",
                "target": "branch",
                "enforcement": "active",
                "rules": [{"type": "pull_request"}, {"type": "update"}],
                "bypass_actors": [
                    actor("OrganizationAdmin", None, "always"),
                    actor("RepositoryRole", 5, "always"),
                    actor("Integration", 103, "pull_request"),
                ],
            },
        }
        self.refs = {"update/fresh": "sha-fresh"}
        self.commits = {"sha-fresh": LATER}
        self.pushes = {"update/fresh": [("sha-fresh", LATER)]}
        self.pulls: dict[str, list[int]] = {"update/fresh": [7]}

    def __call__(self, args, stdin):
        args = list(args)
        self.calls.append((args, stdin))
        env = args[args.index("--env") + 1] if "--env" in args else None
        if args[:2] in (["secret", "set"], ["variable", "set"]):
            self.tick += 1
            store = self.secrets if args[0] == "secret" else self.variables
            store.setdefault(env, {})[args[2]] = stamp(NOW + self.tick)
        if args[:2] == ["secret", "delete"]:
            self.secrets[env].pop(args[2])
        if args[0] != "api":
            return b""
        if "--method" in args:
            self.write(args[2], args[3])
            return b""
        if args[1] in self.failures:
            raise subprocess.CalledProcessError(1, args, stderr=self.failures[args[1]])
        body = self.read(*args[1].partition("?")[::2])
        if body is None:
            raise subprocess.CalledProcessError(
                1, args, stderr=b"gh: Not Found (HTTP 404)"
            )
        return json.dumps(body).encode()

    def read(self, path, query):
        prefix = f"repos/{REPO}/"
        routes = (
            (
                r"environments",
                lambda: {"environments": [{"name": e} for e in self.environments]},
            ),
            (r"environments/([^/]+)/deployment-branch-policies", self.policies),
            (r"environments/([^/]+)/secrets", self.secret_list),
            (r"environments/([^/]+)/variables/([^/]+)", self.variable),
            (r"actions/secrets", lambda: self.secret_list(None)),
            (r"rulesets", lambda: [{"id": i} for i in self.rulesets]),
            (r"rulesets/(\d+)", lambda i: self.rulesets.get(int(i))),
            (r"git/matching-refs/heads/(.+)", self.matching_refs),
            (
                r"commits/(.+)",
                lambda sha: {"commit": {"committer": {"date": self.commits[sha]}}},
            ),
            (r"activity", lambda: self.activity(query)),
            (r"pulls", lambda: self.open_pulls(query)),
        )
        for pattern, handler in routes:
            found = re.fullmatch(prefix + pattern, path)
            if found:
                return handler(*found.groups())
        if path == "orgs/infinito-nexus/installations":
            return {"installations": self.installations}
        slug = path.removeprefix("apps/")
        return {"id": self.apps[slug]} if slug in self.apps else None

    def policies(self, env):
        if env not in self.environments:
            return None
        rules = [p.split(":", maxsplit=1) for p in self.environments[env]]
        return {"branch_policies": [{"type": t, "name": n} for t, n in rules]}

    def secret_list(self, env):
        if env is not None and env not in self.environments:
            return None
        items = self.secrets.get(env, {}).items()
        return {"secrets": [{"name": n, "updated_at": s} for n, s in items]}

    def variable(self, env, name):
        updated = self.variables.get(env, {}).get(name)
        return {"name": name, "updated_at": updated} if updated else None

    def matching_refs(self, prefix):
        return [
            {"ref": f"refs/heads/{b}", "object": {"sha": sha}}
            for b, sha in self.refs.items()
            if b.startswith(prefix)
        ]

    def activity(self, query):
        ref = unquote(query.split("ref=")[1].split("&")[0])
        pushes = self.pushes.get(ref.removeprefix("refs/heads/"), [])
        return [{"ref": ref, "after": sha, "timestamp": at} for sha, at in pushes]

    def open_pulls(self, query):
        branch = unquote(query.split("head=")[1]).split(":", maxsplit=1)[1]
        return [{"number": n} for n in self.pulls.get(branch, [])]

    def write(self, method, path):
        tail = path.removeprefix(f"repos/{REPO}/")
        if method == "PUT":
            self.environments[tail.removeprefix("environments/")] = []
        if method == "POST":
            self.environments[tail.split("/")[1]].append("branch:main")
        if method == "DELETE":
            self.refs.pop(tail.removeprefix("git/refs/heads/"))
        if method == "PATCH":
            number = int(tail.removeprefix("pulls/"))
            self.pulls = {
                b: [n for n in ns if n != number] for b, ns in self.pulls.items()
            }

    def writes(self):
        return [
            a
            for a, _ in self.calls
            if (a[:1] in (["secret"], ["variable"]) and a[1] != "list")
            or "--method" in a
        ]

    def secrets_set(self):
        return [
            (a[2], a[a.index("--env") + 1] if "--env" in a else None, s)
            for a, s in self.calls
            if a[:2] == ["secret", "set"]
        ]

    def marks_set(self):
        return [a for a, _ in self.calls if a[:3] == ["variable", "set", MARK]]


class AppsMainTest(unittest.TestCase):
    def setUp(self) -> None:
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        clock = unittest.mock.patch.object(time, "time", return_value=NOW)
        clock.start()
        self.addCleanup(clock.stop)
        self.tmp = Path(holder.name)
        self.pems = {role: self.tmp / f"{role}.pem" for role in SLUGS}
        for pem in self.pems.values():
            pem.write_bytes(KEY)
        self.said: list[str] = []

    def run_main(self, gh, answers, *extra):
        replies = iter(answers)
        return apps.main(
            ["--repo", REPO, *SLUG_FLAGS, *extra],
            gh=gh,
            ask=lambda _prompt: next(replies),
            say=self.said.append,
        )

    def run_with(self, gh, ask, *extra):
        return apps.main(
            ["--repo", REPO, *SLUG_FLAGS, *extra], gh=gh, ask=ask, say=self.said.append
        )

    def key_answers(self, role, client_id):
        return ["", str(self.pems[role]), client_id, "y"]

    def line(self, start):
        return next(text for text in self.said if text.startswith(start))

    def test_complete_setup_makes_no_write_call(self) -> None:
        gh = FakeGh()
        self.assertEqual(self.run_main(gh, []), 0)
        self.assertEqual(gh.writes(), [])
        self.assertNotIn("❌", "\n".join(self.said))

    def test_keys_reach_gh_through_stdin_only(self) -> None:
        gh = FakeGh()
        gh.secrets = {None: {}, "updater": {}, "auto-merge": {}}
        gh.variables = {}
        answers = [
            *self.key_answers("translate", TRANSLATE_ID),
            *self.key_answers("updater", UPDATER_ID),
            *self.key_answers("merge", MERGE_ID),
            "y",
            "y",
            "y",
        ]
        self.assertEqual(self.run_main(gh, answers), spec.EXIT_NOT_YET)
        self.assertEqual(
            gh.secrets_set(),
            [
                ("TRANSLATE_APP_CLIENT_ID", None, TRANSLATE_ID.encode()),
                ("TRANSLATE_APP_PRIVATE_KEY", None, KEY),
                ("BOT_APP_CLIENT_ID", "updater", UPDATER_ID.encode()),
                ("BOT_APP_PRIVATE_KEY", "updater", KEY),
                ("MERGE_APP_CLIENT_ID", "auto-merge", MERGE_ID.encode()),
                ("MERGE_APP_PRIVATE_KEY", "auto-merge", KEY),
            ],
        )
        self.assertEqual(len(gh.marks_set()), 1)
        for args, _stdin in gh.calls:
            self.assertNotIn(KEY.decode(), " ".join(args))
        self.assertNotIn(KEY.decode(), "\n".join(self.said))
        self.assertFalse(any(pem.exists() for pem in self.pems.values()))

    def test_missing_merge_key_creates_the_app_and_fills_auto_merge(self) -> None:
        gh = FakeGh()
        gh.secrets["auto-merge"] = {}
        del gh.apps[SLUGS["merge"]]
        gh.installations = gh.installations[:2]
        replies = iter(["", "", str(self.pems["merge"]), MERGE_ID, "y", "n"])

        def ask(prompt: str) -> str:
            if "Create GitHub App" in prompt:
                gh.apps[SLUGS["merge"]] = APP_IDS["merge"]
                gh.installations.append(installation("merge"))
            return next(replies)

        self.assertEqual(self.run_with(gh, ask), 0)
        self.assertEqual(
            gh.secrets_set(),
            [
                ("MERGE_APP_CLIENT_ID", "auto-merge", MERGE_ID.encode()),
                ("MERGE_APP_PRIVATE_KEY", "auto-merge", KEY),
            ],
        )
        created = next(line for line in self.said if "settings/apps/new?" in line)
        self.assertIn("workflows=write", created)
        self.assertIn("pull_requests=write", created)
        self.assertIn("webhook_active=false", created)

    def test_missing_auto_merge_environment_is_created_main_only(self) -> None:
        gh = FakeGh()
        del gh.environments["auto-merge"]
        del gh.secrets["auto-merge"]
        answers = [*self.key_answers("merge", MERGE_ID), "n"]
        self.assertEqual(self.run_main(gh, answers), 0)
        api = [a[2:] for a, _ in gh.calls if a[0] == "api" and "--method" in a]
        self.assertEqual(api[0][:2], ["PUT", f"repos/{REPO}/environments/auto-merge"])
        self.assertEqual(
            api[1][:2],
            [
                "POST",
                f"repos/{REPO}/environments/auto-merge/deployment-branch-policies",
            ],
        )
        self.assertIn("name=main", api[1])
        self.assertEqual(gh.environments["auto-merge"], ["branch:main"])

    def test_young_updater_key_stops_with_the_unlock_time(self) -> None:
        gh = FakeGh()
        gh.secrets["updater"]["BOT_APP_PRIVATE_KEY"] = stamp(NOW - 700)
        gh.variables["updater"][MARK] = stamp(NOW - 600)
        gh.rulesets[2]["bypass_actors"] = gh.rulesets[2]["bypass_actors"][:2]
        self.assertEqual(self.run_main(gh, []), spec.EXIT_NOT_YET)
        unlock = api.clock(NOW - 600 + spec.INSTALLATION_TOKEN_SECONDS)
        self.assertIn(
            f"   Run this command again after {unlock}; it continues from there.",
            self.said,
        )
        self.assertNotIn("   Scroll to 'Bypass list'.", self.said)
        self.assertEqual(gh.writes(), [])

    def test_stored_key_older_than_the_translation_key_is_rotated(self) -> None:
        gh = FakeGh()
        gh.secrets["updater"] = dict.fromkeys(spec.UPDATER_NAMES, OLD)
        answers = [*self.key_answers("updater", UPDATER_ID), "n"]
        self.assertEqual(self.run_main(gh, answers), spec.EXIT_NOT_YET)
        self.assertIn("predates the translation App", self.line("  ❌ prerequisite 3"))
        self.assertEqual([n for n, _, _ in gh.secrets_set()], list(spec.UPDATER_NAMES))
        self.assertEqual(len(gh.marks_set()), 1)

    def test_unconfirmed_old_key_deletion_is_asked_again(self) -> None:
        gh = FakeGh()
        gh.secrets["updater"] = {}
        answers = ["", str(self.pems["updater"]), UPDATER_ID, "n", "", "y", "n"]
        self.assertEqual(self.run_main(gh, answers), spec.EXIT_NOT_YET)
        retry = [t for t in self.said if t.startswith("   Delete the older keys first")]
        self.assertEqual(len(retry), 2)
        self.assertEqual(len(gh.marks_set()), 1)
        self.assertEqual([n for n, _, _ in gh.secrets_set()], list(spec.UPDATER_NAMES))

    def test_rerun_after_an_unconfirmed_deletion_asks_again(self) -> None:
        gh = FakeGh()
        gh.secrets["updater"] = dict.fromkeys(spec.UPDATER_NAMES, LATER)
        self.assertEqual(self.run_main(gh, ["n", "y"]), spec.EXIT_NOT_YET)
        self.assertIn("nobody confirmed", self.line("  ❌ prerequisite 3"))
        self.assertEqual(gh.secrets_set(), [])
        self.assertEqual(len(gh.marks_set()), 1)

    def test_stale_update_branches_go_only_after_yes(self) -> None:
        def fake():
            gh = FakeGh()
            gh.refs.update({"update/old": "sha-old", "dependabot/npm/x": "sha-dep"})
            gh.pushes.update(
                {
                    "update/old": [("sha-old", OLD)],
                    "dependabot/npm/x": [("sha-dep", OLD)],
                }
            )
            gh.pulls["update/old"] = [11]
            return gh

        refused = fake()
        with self.assertRaises(SystemExit):
            self.run_main(refused, ["n"])
        self.assertEqual(refused.writes(), [])
        self.assertIn("     dependabot/npm/x", self.said)

        accepted = fake()
        self.assertEqual(self.run_main(accepted, ["y"]), 0)
        self.assertEqual(sorted(accepted.refs), ["update/fresh"])
        self.assertIn(
            [
                "api",
                "--method",
                "PATCH",
                f"repos/{REPO}/pulls/11",
                "-f",
                "state=closed",
            ],
            accepted.writes(),
        )
        self.assertEqual(accepted.pulls["update/fresh"], [7])

    def test_forged_commit_date_does_not_hide_an_old_push(self) -> None:
        gh = FakeGh()
        gh.refs.update({"update/forged": "sha-forged", "update/unlogged": "sha-x"})
        gh.commits.update({"sha-forged": LATER, "sha-x": LATER})
        gh.pushes["update/forged"] = [("sha-forged", OLD), ("sha-other", LATER)]
        self.assertEqual(self.run_main(gh, ["y"]), 0)
        self.assertEqual(sorted(gh.refs), ["update/fresh"])

    def test_updater_app_on_the_main_bypass_list_is_reported(self) -> None:
        gh = FakeGh()
        gh.rulesets[2]["bypass_actors"].append(actor("Integration", 101, "always"))
        self.assertEqual(self.run_main(gh, [""]), 1)
        self.assertIn(
            f"⚠️ {SLUGS['updater']} must leave the Main bypass list",
            self.line("  ❌ merge App the only bypass actor"),
        )
        self.assertIn(
            f"   ⚠️ Next to {SLUGS['updater']} open the '...' menu and press 'Delete bypass'.",
            self.said,
        )
        self.assertEqual(gh.writes(), [])

    def test_any_other_main_bypass_actor_is_reported(self) -> None:
        gh = FakeGh()
        gh.rulesets[2]["bypass_actors"].append(actor("Integration", 555, "always"))
        self.assertEqual(self.run_main(gh, [""]), 1)
        self.assertIn(
            "Integration 555 must leave",
            self.line("  ❌ merge App the only bypass actor"),
        )

    def test_missing_update_ruleset_is_guided_and_rechecked(self) -> None:
        gh = FakeGh()
        guard = gh.rulesets.pop(1)
        replies = iter([""])

        def ask(prompt: str) -> str:
            if "ruleset is saved" in prompt:
                gh.rulesets[1] = guard
            return next(replies)

        self.assertEqual(self.run_with(gh, ask), 0)
        self.assertIn(
            f"   Open https://github.com/{REPO}/settings/rules/new?target=branch",
            self.said,
        )

    def test_update_ruleset_with_exclude_or_weak_bypass_fails_prerequisite_1(
        self,
    ) -> None:
        def exclude(ruleset):
            ruleset["conditions"]["ref_name"]["exclude"] = ["refs/heads/update/keep"]

        def weak(ruleset):
            ruleset["bypass_actors"][1]["bypass_mode"] = "pull_request"

        for change in (exclude, weak):
            with self.subTest(change=change.__name__):
                self.said.clear()
                gh = FakeGh()
                change(gh.rulesets[1])
                self.assertEqual(self.run_main(gh, [""]), 1)
                self.line("  ❌ prerequisite 1")

    def test_rotate_updater_replaces_a_stored_key(self) -> None:
        gh = FakeGh()
        answers = [*self.key_answers("updater", UPDATER_ID), "n"]
        self.assertEqual(
            self.run_main(gh, answers, "--rotate-updater"), spec.EXIT_NOT_YET
        )
        self.assertEqual([n for n, _, _ in gh.secrets_set()], list(spec.UPDATER_NAMES))

    def test_key_copies_outside_their_environment_are_deleted_after_yes(self) -> None:
        def fake():
            gh = FakeGh()
            gh.secrets[None].update(
                {"BOT_APP_PRIVATE_KEY": OLD, "DOCKERHUB_TOKEN": OLD}
            )
            gh.secrets["updater"]["MERGE_APP_PRIVATE_KEY"] = OLD
            return gh

        refused = fake()
        with self.assertRaises(SystemExit):
            self.run_main(refused, ["n"])
        self.assertEqual(refused.writes(), [])

        accepted = fake()
        self.assertEqual(self.run_main(accepted, ["y"]), 0)
        self.assertEqual(
            [a for a in accepted.writes() if a[:2] == ["secret", "delete"]],
            [
                ["secret", "delete", "BOT_APP_PRIVATE_KEY", "--repo", REPO],
                [
                    "secret",
                    "delete",
                    "MERGE_APP_PRIVATE_KEY",
                    "--repo",
                    REPO,
                    "--env",
                    "updater",
                ],
            ],
        )

    def test_repository_merge_copy_stays_until_auto_merge_holds_its_own(self) -> None:
        gh = FakeGh()
        gh.secrets["auto-merge"] = {}
        gh.secrets[None]["MERGE_APP_PRIVATE_KEY"] = OLD
        answers = [*self.key_answers("merge", MERGE_ID), "y", "n"]
        self.assertEqual(self.run_main(gh, answers), 0)
        order = [
            a[:3] + a[-2:]
            for a in gh.writes()
            if a[:2] in (["secret", "set"], ["secret", "delete"])
        ]
        self.assertEqual(
            order[-1], ["secret", "delete", "MERGE_APP_PRIVATE_KEY", "--repo", REPO]
        )
        self.assertEqual(order[1][2], "MERGE_APP_PRIVATE_KEY")
        self.assertEqual(order[1][-1], "auto-merge")

    def test_gh_failure_is_reported_without_traceback(self) -> None:
        gh = FakeGh()
        gh.failures["orgs/infinito-nexus/installations?per_page=100"] = (
            b"gh: Resource not accessible by integration (HTTP 403)"
        )
        self.assertEqual(self.run_main(gh, []), 1)
        report = "\n".join(self.said)
        self.assertIn("(HTTP 403)", report)
        self.assertIn("read:org", report)

    def test_missing_environment_is_created_main_only(self) -> None:
        gh = FakeGh()
        del gh.environments["updater"]
        del gh.secrets["updater"]
        answers = ["", str(self.pems["updater"]), UPDATER_ID, "y", "n"]
        self.assertEqual(self.run_main(gh, answers), spec.EXIT_NOT_YET)
        api = [a for a, _ in gh.calls if a[0] == "api" and "--method" in a]
        self.assertEqual(api[0][2:4], ["PUT", f"repos/{REPO}/environments/updater"])
        self.assertIn("name=main", api[1])

    def test_environment_open_to_other_branches_stops_before_any_secret(self) -> None:
        for policies in (["branch:main", "branch:feature/*"], ["tag:main"]):
            with self.subTest(policies=policies):
                gh = FakeGh()
                gh.environments["updater"] = policies
                gh.secrets["updater"] = {}
                with self.assertRaises(SystemExit):
                    self.run_main(gh, self.key_answers("updater", UPDATER_ID))
                self.assertEqual(gh.secrets_set(), [])

    def test_file_without_usable_rsa_key_stops_before_any_secret(self) -> None:
        for body in (b"not a key", TRUNCATED_KEY, EC_KEY):
            with self.subTest(body=body[:30]):
                self.pems["updater"].write_bytes(body)
                gh = FakeGh()
                with self.assertRaises(SystemExit):
                    self.run_main(
                        gh, self.key_answers("updater", UPDATER_ID), "--rotate-updater"
                    )
                self.assertEqual(gh.secrets_set(), [])

    def test_client_id_must_be_an_app_client_id(self) -> None:
        gh = FakeGh()
        with self.assertRaises(SystemExit):
            self.run_main(
                gh, ["", str(self.pems["updater"]), "12345", "n"], "--rotate-updater"
            )
        self.assertEqual(gh.secrets_set(), [])
        self.assertTrue(self.pems["updater"].exists())

    def test_downloads_offers_only_the_key_generated_during_the_step(self) -> None:
        downloads = self.tmp / "downloads"
        downloads.mkdir()
        stale = downloads / "old.pem"
        stale.write_bytes(b"stale")
        os.utime(stale, (NOW - 1, NOW - 1))
        fresh = downloads / "infinito-nexus-updater.private-key.pem"
        replies = iter(["", UPDATER_ID, "y", "n"])

        def ask(prompt: str) -> str:
            if "use it" in prompt:
                return ""
            if "Press Enter when done" in prompt:
                fresh.write_bytes(KEY)
                os.utime(fresh, (NOW + 1, NOW + 1))
            return next(replies)

        gh = FakeGh()
        gh.secrets["updater"] = {}
        code = self.run_with(gh, ask, "--downloads", str(downloads))
        self.assertEqual(code, spec.EXIT_NOT_YET)
        self.assertIn(f"   Found the new key {fresh}", self.said)
        self.assertEqual(gh.secrets_set()[1], ("BOT_APP_PRIVATE_KEY", "updater", KEY))


if __name__ == "__main__":
    unittest.main()
