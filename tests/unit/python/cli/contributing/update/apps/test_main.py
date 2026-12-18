# covers: cli/contributing/update/apps/__main__.py cli/contributing/update/apps/api.py cli/contributing/update/apps/coverage.py cli/contributing/update/apps/spec.py
from __future__ import annotations

import base64
import http.client
import http.server
import json
import os
import re
import subprocess
import tempfile
import threading
import time
import unittest.mock
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import unquote

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa

import cli.contributing.update.apps.__main__ as apps
from cli.contributing.update.apps import api, coverage, spec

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
CLIENT_SLUGS = {
    UPDATER_ID: SLUGS["updater"],
    TRANSLATE_ID: SLUGS["translate"],
    MERGE_ID: SLUGS["merge"],
}
SLUG_FLAGS = tuple(f"--{role}-slug={slug}" for role, slug in SLUGS.items())
APP_IDS = {"updater": 101, "translate": 102, "merge": 103, "dependabot": 29110}
WRITE = {"contents": "write", "pull_requests": "write", "workflows": "write"}
MARK = spec.KEYS_DELETED_VARIABLE
PAGE = 100
PROBE_TOKEN = "ghs_probe0000000000000000000000000000"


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


def first_page(body):
    if isinstance(body, list):
        return body[:PAGE]
    return {k: v[:PAGE] if isinstance(v, list) else v for k, v in body.items()}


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
                "updated_at": OLD,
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
        if "--paginate" in args:
            key = args[args.index("--jq") + 1].removeprefix(".").removesuffix("[]")
            listed = body[key] if key else body
            return "".join(json.dumps(item) + "\n" for item in listed).encode()
        return json.dumps(first_page(body)).encode()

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
                r"git/ref/heads/(.+)",
                lambda b: {"object": {"sha": self.refs[b]}} if b in self.refs else None,
            ),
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
                return handler(*(unquote(group) for group in found.groups()))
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
        head = unquote(query.split("head=")[1].split("&")[0])
        branch = head.split(":", maxsplit=1)[1]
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


class FakeHttp:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, dict[str, str], bytes | None]] = []
        self.accounts: list[str | None] = ["infinito-nexus"]
        self.mint_status = 201
        self.delete_status = 204
        self.delete_error: Exception | None = None

    def __call__(self, method, url, headers, body):
        self.calls.append((method, url, headers, body))
        path = url.removeprefix(f"{spec.API_URL}/")
        if method == "GET" and path == "app":
            jwt = headers["Authorization"].removeprefix("Bearer ")
            claims = jwt.split(".")[1]
            issuer = json.loads(base64.urlsafe_b64decode(claims + "=" * 4))["iss"]
            return 200, json.dumps({"slug": CLIENT_SLUGS[issuer]}).encode()
        if method == "GET" and path.startswith("app/installations"):
            found = [
                {
                    "id": 700 + n,
                    "account": {"login": login} if login else {"slug": "enterprise"},
                }
                for n, login in enumerate(self.accounts)
            ]
            return 200, json.dumps(found).encode()
        if method == "POST":
            if self.mint_status != 201:
                return self.mint_status, b'{"message": "not accessible"}'
            return 201, json.dumps({"token": PROBE_TOKEN}).encode()
        if method == "DELETE":
            if self.delete_error is not None:
                raise self.delete_error
            return self.delete_status, b""
        return 404, b""

    def bearers(self, method):
        return [h["Authorization"] for m, _, h, _ in self.calls if m == method]


LANDED: list[str | None] = []


def raiser(error: Exception):
    def broken(*_args):
        raise error

    return broken


class Redirecting(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/landing":
            LANDED.append(self.headers.get("Authorization"))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"{}")
            return
        self.send_response(302)
        self.send_header("Location", "/landing")
        self.end_headers()

    def log_message(self, *_args):
        pass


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
        self.http = FakeHttp()

    def run_main(self, gh, answers, *extra):
        replies = iter(answers)
        return self.run_with(gh, lambda _prompt: next(replies), *extra)

    def run_with(self, gh, ask, *extra):
        return apps.main(
            ["--repo", REPO, *SLUG_FLAGS, *extra],
            gh=gh,
            http=self.http,
            ask=ask,
            say=self.said.append,
        )

    def final_failures(self):
        start = len(self.said) - self.said[::-1].index(f"\nSetup of {REPO}:")
        return [text for text in self.said[start:] if text.startswith("  ❌")]

    def assert_settled(self, code):
        self.assertEqual(code, 0)
        self.assertEqual(self.final_failures(), [])

    def key_answers(self, role, client_id):
        return ["", str(self.pems[role]), client_id, "y"]

    def line(self, start):
        return next(text for text in self.said if text.startswith(start))

    def test_complete_setup_makes_no_write_call(self) -> None:
        gh = FakeGh()
        self.assert_settled(self.run_main(gh, []))
        self.assertEqual(gh.writes(), [])
        self.assertEqual(self.http.calls, [])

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
        self.assertFalse(any("coverage unproven" in text for text in self.said))
        self.assertEqual(
            self.http.bearers("DELETE"), [f"Bearer {PROBE_TOKEN}"] * len(SLUGS)
        )
        minted = [
            (url, json.loads(body))
            for method, url, _, body in self.http.calls
            if method == "POST"
        ]
        self.assertEqual(
            [body for _, body in minted], [{"repositories": ["core"]}] * len(SLUGS)
        )
        report = "\n".join(self.said)
        self.assertNotIn(PROBE_TOKEN, report)
        for bearer in self.http.bearers("GET"):
            self.assertNotIn(bearer.removeprefix("Bearer "), report)

    def test_app_jwt_is_signed_by_the_app_key_for_its_client_id(self) -> None:
        jwt = coverage.app_jwt(KEY, UPDATER_ID)
        header, claims, signature = jwt.split(".")

        def decode(part):
            return base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))

        public = serialization.load_pem_private_key(KEY, password=None).public_key()
        public.verify(
            decode(signature),
            f"{header}.{claims}".encode(),
            padding.PKCS1v15(),
            hashes.SHA256(),
        )
        self.assertEqual(json.loads(decode(header)), {"alg": "RS256", "typ": "JWT"})
        self.assertEqual(
            json.loads(decode(claims)),
            {"iat": int(NOW) - 60, "exp": int(NOW) + 540, "iss": UPDATER_ID},
        )

    def test_check_only_run_leaves_coverage_unproven(self) -> None:
        gh = FakeGh()
        self.assertEqual(self.run_main(gh, []), 0)
        slugs = ", ".join(SLUGS.values())
        self.assertIn(
            f"  ⚠️ installation coverage unproven: run the key step ({slugs})",
            self.said,
        )
        self.assertEqual(self.said[-1], "\nEverything is set up; nothing to do.")
        self.assertEqual(self.http.calls, [])

    def test_unreachable_github_is_one_error_line(self) -> None:
        def unreachable(method, url, headers, body):
            raise urllib.error.URLError("Name or service not known")

        self.http = unreachable
        gh = FakeGh()
        code = self.run_main(
            gh, self.key_answers("updater", UPDATER_ID), "--rotate-updater"
        )
        self.assertEqual(code, 1)
        self.assertIn(
            f"\n❌ GET {spec.API_URL}/app as {SLUGS['updater']} "
            "failed: Name or service not known",
            self.said,
        )
        self.assertEqual(gh.secrets_set(), [])

    def test_run_http_refuses_every_url_outside_the_api(self) -> None:
        urls = (
            "http://api.github.com/app/installations",
            "https://evil.example/app/installations",
            "https://api.github.com.evil.example/app/installations",
            "https://user:pw@api.github.com/app/installations",
            "https://api.github.com:8443/app/installations",
        )
        opener = unittest.mock.patch.object(urllib.request.OpenerDirector, "open")
        opened = opener.start()
        self.addCleanup(opener.stop)
        for url in urls:
            with self.subTest(url=url):
                with self.assertRaises(spec.AppRequestError) as refused:
                    api.run_http("GET", url, {"Authorization": "Bearer hush"}, None)
                self.assertNotIn("hush", str(refused.exception))
                self.assertNotIn("pw", str(refused.exception))
        opened.assert_not_called()

    def test_run_http_refuses_a_redirect_and_keeps_the_bearer(self) -> None:
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Redirecting)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        LANDED.clear()
        base = f"http://127.0.0.1:{server.server_port}"
        bypass = {"no_proxy": "*", "NO_PROXY": "*"}
        with (
            unittest.mock.patch.object(api, "API_URL", base),
            unittest.mock.patch.dict(os.environ, bypass),
            self.assertRaises(spec.AppRequestError) as refused,
        ):
            api.run_http(
                "GET",
                f"{base}/app/installations",
                {"Authorization": "Bearer hush"},
                None,
            )
        self.assertEqual(LANDED, [])
        self.assertIn(
            "GET /app/installations answered HTTP 302, a redirect; refused",
            str(refused.exception),
        )
        self.assertNotIn("hush", str(refused.exception))

    def test_broken_connection_is_one_error_line(self) -> None:
        errors = (
            ConnectionResetError("Connection reset by peer"),
            http.client.IncompleteRead(b""),
        )
        for error in errors:
            with self.subTest(error=type(error).__name__):
                self.said.clear()
                self.pems["updater"].write_bytes(KEY)
                self.http = raiser(error)
                gh = FakeGh()
                code = self.run_main(
                    gh, self.key_answers("updater", UPDATER_ID), "--rotate-updater"
                )
                self.assertEqual(code, 1)
                failed = [text for text in self.said if text.startswith("\n❌ GET ")]
                self.assertEqual(len(failed), 1, self.said)
                self.assertIn(
                    f"{spec.API_URL}/app as {SLUGS['updater']} failed:",
                    failed[0],
                )
                self.assertEqual(gh.secrets_set(), [])

    def rotate(self, gh):
        answers = [*self.key_answers("updater", UPDATER_ID), "n"]
        return self.run_main(gh, answers, "--rotate-updater")

    def test_owner_login_matches_case_blind_past_an_enterprise_installation(
        self,
    ) -> None:
        self.http.accounts = [None, "Infinito-Nexus"]
        self.assertEqual(self.rotate(FakeGh()), spec.EXIT_NOT_YET)
        posted = [url for method, url, _, _ in self.http.calls if method == "POST"]
        self.assertEqual(
            posted, [f"{spec.API_URL}/app/installations/701/access_tokens"]
        )
        self.assertIn(
            f"   proved that {SLUGS['updater']} can mint a token for {REPO}", self.said
        )

    def test_unrevoked_probe_token_is_reported(self) -> None:
        self.http.delete_status = 404
        self.assertEqual(self.rotate(FakeGh()), spec.EXIT_NOT_YET)
        self.assertIn(
            f"   could not revoke the probe token of {SLUGS['updater']} (HTTP 404); "
            "it expires within an hour",
            self.said,
        )
        self.assertNotIn(PROBE_TOKEN, "\n".join(self.said))

    def test_unexpected_mint_status_stops_before_any_secret(self) -> None:
        self.http.mint_status = 500
        gh = FakeGh()
        with self.assertRaises(SystemExit) as stop:
            self.run_main(
                gh, self.key_answers("updater", UPDATER_ID), "--rotate-updater"
            )
        self.assertEqual(
            str(stop.exception),
            f"{SLUGS['updater']} could not mint a token for {REPO}: HTTP 500",
        )
        self.assertEqual(gh.secrets_set(), [])
        self.assertEqual(self.http.bearers("DELETE"), [])

    def test_key_copy_in_an_environment_with_a_slash_is_found(self) -> None:
        gh = FakeGh()
        gh.environments["release/canary"] = []
        gh.secrets["release/canary"] = {"BOT_APP_PRIVATE_KEY": OLD}
        self.assert_settled(self.run_main(gh, ["y"]))
        self.assertIn(
            [
                *["secret", "delete", "BOT_APP_PRIVATE_KEY"],
                *["--repo", REPO, "--env", "release/canary"],
            ],
            gh.writes(),
        )
        self.assertIn(
            f"repos/{REPO}/environments/release%2Fcanary/secrets?per_page=100",
            [args[1] for args, _ in gh.calls if args[0] == "api"],
        )

    def test_key_of_another_app_stops_before_any_secret(self) -> None:
        gh = FakeGh()
        with self.assertRaises(SystemExit) as stop:
            self.run_main(gh, self.key_answers("updater", MERGE_ID), "--rotate-updater")
        self.assertEqual(
            str(stop.exception),
            f"the key and Client ID belong to the App {SLUGS['merge']}, "
            f"not to {SLUGS['updater']}",
        )
        self.assertEqual(gh.secrets_set(), [])
        self.assertEqual(self.http.bearers("POST"), [])

    def test_failed_revocation_keeps_the_proof(self) -> None:
        self.http.delete_error = ConnectionResetError("Connection reset by peer")
        gh = FakeGh()
        self.assertEqual(self.rotate(gh), spec.EXIT_NOT_YET)
        self.assertIn(
            f"   could not revoke the probe token of {SLUGS['updater']} "
            f"(DELETE {spec.API_URL}/installation/token as {SLUGS['updater']} "
            "failed: Connection reset by peer); it expires within an hour",
            self.said,
        )
        self.assertEqual([n for n, _, _ in gh.secrets_set()], list(spec.UPDATER_NAMES))
        self.assertNotIn(PROBE_TOKEN, "\n".join(self.said))

    def test_lost_update_ruleset_stops_the_merge_bypass(self) -> None:
        gh = FakeGh()
        gh.rulesets[2]["bypass_actors"] = gh.rulesets[2]["bypass_actors"][:2]

        def ask(prompt: str) -> str:
            if "pull-request code" in prompt:
                del gh.rulesets[1]
            return "y"

        with self.assertRaises(SystemExit) as stop:
            self.run_with(gh, ask)
        self.assertIn("prerequisite 1 no longer holds", str(stop.exception))
        self.assertFalse(any("Press 'Add bypass'" in text for text in self.said))

    def test_stale_head_after_a_ruleset_change_stops_the_merge_bypass(self) -> None:
        gh = FakeGh()
        gh.rulesets[2]["bypass_actors"] = gh.rulesets[2]["bypass_actors"][:2]

        def ask(prompt: str) -> str:
            if "pull-request code" in prompt:
                gh.rulesets[1]["updated_at"] = "2026-07-01T00:00:00Z"
                gh.refs["update/early"] = "sha-early"
                gh.pushes["update/early"] = [("sha-early", "2026-06-01T00:00:00Z")]
            return "y"

        with self.assertRaises(SystemExit) as stop:
            self.run_with(gh, ask)
        self.assertIn("prerequisite 4 no longer holds", str(stop.exception))
        self.assertFalse(any("Press 'Add bypass'" in text for text in self.said))

    def test_prove_checks_a_held_key_without_writing(self) -> None:
        gh = FakeGh()
        answers = [str(self.pems["merge"]), MERGE_ID, "n"]
        self.assertEqual(self.run_main(gh, answers, "--prove", "merge"), 0)
        self.assertEqual(gh.writes(), [])
        self.assertIn(
            f"   proved that {SLUGS['merge']} can mint a token for {REPO}", self.said
        )
        self.assertIn(
            "  ⚠️ installation coverage unproven: run the key step "
            f"({SLUGS['updater']}, {SLUGS['translate']})",
            self.said,
        )
        self.assertTrue(self.pems["merge"].exists())

    def test_installation_without_the_repository_stops_before_any_secret(
        self,
    ) -> None:
        for status in (422, 404):
            with self.subTest(status=status):
                self.pems["updater"].write_bytes(KEY)
                self.http = FakeHttp()
                self.http.mint_status = status
                gh = FakeGh()
                with self.assertRaises(SystemExit) as stop:
                    self.run_main(
                        gh, self.key_answers("updater", UPDATER_ID), "--rotate-updater"
                    )
                self.assertIn(
                    f"{SLUGS['updater']} is not installed on {REPO}",
                    str(stop.exception),
                )
                self.assertEqual(gh.secrets_set(), [])
                self.assertEqual(self.http.bearers("DELETE"), [])

    def test_app_without_installation_on_the_owner_stops(self) -> None:
        self.http.accounts = ["someone-else"]
        gh = FakeGh()
        with self.assertRaises(SystemExit) as stop:
            self.run_main(
                gh, self.key_answers("updater", UPDATER_ID), "--rotate-updater"
            )
        message = str(stop.exception)
        self.assertIn(f"{SLUGS['updater']} is not installed on infinito-nexus", message)
        self.assertIn(f"settings/apps/{SLUGS['updater']}/installations", message)
        self.assertEqual(gh.secrets_set(), [])
        self.assertEqual([m for m, _, _, _ in self.http.calls], ["GET", "GET"])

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

        self.assert_settled(self.run_with(gh, ask))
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
        self.assert_settled(self.run_main(gh, answers))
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
        self.assert_settled(self.run_main(accepted, ["y"]))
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
        self.assert_settled(self.run_main(gh, ["y"]))
        self.assertEqual(sorted(gh.refs), ["update/fresh"])

    def test_head_pushed_before_the_update_ruleset_changed_is_stale(self) -> None:
        gh = FakeGh()
        gh.rulesets[1]["updated_at"] = "2026-07-01T00:00:00Z"
        gh.refs["update/early"] = "sha-early"
        gh.pushes["update/early"] = [("sha-early", "2026-06-01T00:00:00Z")]
        self.assert_settled(self.run_main(gh, ["y"]))
        self.assertEqual(sorted(gh.refs), ["update/fresh"])

    def test_unknown_update_ruleset_change_keeps_prerequisite_4_open(self) -> None:
        gh = FakeGh()
        del gh.rulesets[1]["updated_at"]
        self.assertEqual(self.run_main(gh, []), 1)
        self.assertIn(
            "ruleset Update branches reports no updated_at",
            self.line("  ❌ prerequisite 4"),
        )

    def test_branch_pushed_during_the_confirmation_is_kept(self) -> None:
        gh = FakeGh()
        gh.refs["update/old"] = "sha-old"
        gh.pushes["update/old"] = [("sha-old", OLD)]
        gh.pulls["update/old"] = [11]

        def ask(_prompt: str) -> str:
            gh.refs["update/old"] = "sha-new"
            gh.pushes["update/old"].append(("sha-new", LATER))
            return "y"

        self.assert_settled(self.run_with(gh, ask))
        self.assertEqual(gh.refs["update/old"], "sha-new")
        self.assertEqual(gh.pulls["update/old"], [11])
        self.assertIn(
            "   kept branch update/old: its head changed since the listing", self.said
        )

    def test_key_copy_past_the_first_page_is_found(self) -> None:
        fillers = {f"FILLER_{i:03d}": OLD for i in range(PAGE)}

        def repository(gh):
            gh.secrets[None].update({**fillers, "BOT_APP_PRIVATE_KEY": OLD})
            return ["secret", "delete", "BOT_APP_PRIVATE_KEY", "--repo", REPO]

        def environment(gh):
            gh.environments.update({f"env-{i:03d}": [] for i in range(PAGE)})
            gh.environments["late"] = []
            gh.secrets["late"] = {"MERGE_APP_PRIVATE_KEY": OLD}
            return [
                *["secret", "delete", "MERGE_APP_PRIVATE_KEY"],
                *["--repo", REPO, "--env", "late"],
            ]

        for place in (repository, environment):
            with self.subTest(place=place.__name__):
                gh = FakeGh()
                expected = place(gh)
                self.assert_settled(self.run_main(gh, ["y"]))
                self.assertIn(expected, gh.writes())

    def test_merge_bypass_waits_for_the_workflow_confirmation(self) -> None:
        gh = FakeGh()
        gh.rulesets[2]["bypass_actors"] = gh.rulesets[2]["bypass_actors"][:2]
        with self.assertRaises(SystemExit):
            self.run_main(gh, ["n"])
        self.assertFalse(any("Press 'Add bypass'" in text for text in self.said))
        searches = [text for text in self.said if "github.com/search?" in text]
        self.assertEqual(
            [text.rsplit("+", maxsplit=1)[1] for text in searches],
            ["updater&type=code", "auto-merge&type=code"],
        )
        self.assertIn("pull_request_target", "\n".join(self.said))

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

        self.assert_settled(self.run_with(gh, ask))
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
        self.assert_settled(self.run_main(accepted, ["y"]))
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
        self.assert_settled(self.run_main(gh, answers))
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
