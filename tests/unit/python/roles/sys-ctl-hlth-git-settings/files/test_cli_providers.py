import contextlib
import importlib.util
import io
import json
import sys
import tempfile
import threading
import unittest
import unittest.mock
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

from utils import PROJECT_ROOT

SCRIPT_DIR = PROJECT_ROOT / "roles/sys-ctl-hlth-git-settings/files/python"
sys.path.insert(0, str(SCRIPT_DIR))
_spec = importlib.util.spec_from_file_location(
    "git_settings_cli", SCRIPT_DIR / "script.py"
)
script = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(script)
git_core = importlib.import_module("git.core")

ORG = "o"
BRANCH = "main"
ANSWERS = {
    "github": {
        f"orgs/{ORG}/members": [{"login": "owner"}],
        f"repos/{ORG}/core": {"default_branch": BRANCH},
        f"repos/{ORG}/core/branches/{BRANCH}/protection": {
            "required_signatures": {"enabled": True},
            "required_pull_request_reviews": {
                "required_approving_review_count": 2,
                "require_code_owner_reviews": True,
                "dismiss_stale_reviews": True,
            },
            "allow_force_pushes": {"enabled": False},
            "allow_deletions": {"enabled": False},
        },
        f"repos/{ORG}/core/rules/branches/{BRANCH}": [],
        f"repos/{ORG}/core/collaborators": [{"login": "bob", "role_name": "write"}],
        f"repos/{ORG}/core/keys": [{"id": 7, "title": "deploy", "read_only": True}],
        f"repos/{ORG}/core/actions/permissions": {"enabled": True},
        f"repos/{ORG}/core/actions/permissions/workflow": {},
        f"repos/{ORG}/core/contents/.github/workflows": [],
        f"repos/{ORG}/core/secret-scanning/alerts": [],
        f"repos/{ORG}/core/dependabot/alerts": [],
    },
    "gitea": {
        f"orgs/{ORG}/teams": [{"id": 1, "name": "Owners"}],
        "teams/1/members": [{"login": "owner"}],
        f"repos/{ORG}/core": {"default_branch": BRANCH},
        f"repos/{ORG}/core/branch_protections": [
            {
                "rule_name": BRANCH,
                "require_signed_commits": True,
                "required_approvals": 2,
                "dismiss_stale_approvals": True,
                "enable_force_push": False,
            }
        ],
        f"repos/{ORG}/core/collaborators": [{"login": "bob"}],
        f"repos/{ORG}/core/collaborators/bob/permission": {"permission": "write"},
        f"repos/{ORG}/core/keys": [{"id": 7, "title": "deploy", "read_only": True}],
        f"repos/{ORG}/core/contents/.github/workflows": [],
    },
    "gitlab": {
        f"groups/{ORG}/members": [{"username": "owner", "access_level": 50}],
        f"projects/{ORG}/core": {"default_branch": BRANCH},
        f"projects/{ORG}/core/protected_branches/{BRANCH}": {
            "allow_force_push": False,
            "code_owner_approval_required": True,
        },
        f"projects/{ORG}/core/approvals": {
            "approvals_before_merge": 2,
            "reset_approvals_on_push": True,
        },
        f"projects/{ORG}/core/members": [{"username": "bob", "access_level": 30}],
        f"projects/{ORG}/core/deploy_keys": [
            {"id": 7, "title": "deploy", "can_push": False}
        ],
    },
}
UNSUPPORTED = {
    "github": set(),
    "gitea": {
        ("branch_protection", "require_code_owner_review"),
        ("actions", "*"),
        ("secret_scanning", "*"),
        ("dependabot", "*"),
    },
    "gitlab": {
        ("branch_protection", "required_signatures"),
        ("actions", "*"),
        ("pull_request_target", "*"),
        ("secret_scanning", "*"),
        ("dependabot", "*"),
    },
}
COLLABORATOR_ROLE = {"github": "write", "gitea": "write", "gitlab": "developer"}


class _Stub(BaseHTTPRequestHandler):
    def do_GET(self):
        provider, path = unquote(urlsplit(self.path).path).strip("/").split("/", 1)
        payload = ANSWERS[provider].get(path)
        body = json.dumps(payload if payload is not None else {"message": "Not Found"})
        self.send_response(200 if payload is not None else 404)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body.encode())

    def log_message(self, *args):
        pass


def expected(provider):
    return {
        "organization": ORG,
        "owners": ["owner"],
        "repositories": {
            "core": {
                "branch_protection": {
                    "required_signatures": True,
                    "required_approving_review_count": 2,
                    "require_code_owner_review": True,
                    "dismiss_stale_reviews": True,
                    "force_push_blocked": True,
                    "deletion_blocked": True,
                },
                "collaborators": {"bob": COLLABORATOR_ROLE[provider]},
                "deploy_keys": [{"id": 7, "title": "deploy", "read_only": True}],
                "actions": {"enabled": True},
                "pull_request_target": [],
                "open_secret_scanning_alerts": 0,
                "open_dependabot_alerts": 0,
            }
        },
    }


class TestProviderCli(unittest.TestCase):
    def setUp(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), _Stub)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.url = f"http://127.0.0.1:{server.server_address[1]}"
        self.tmp = Path(tempfile.mkdtemp())
        (self.tmp / "token").write_text("token\n", encoding="utf-8")

    def run_cli(self, provider):
        expected_file = self.tmp / f"{provider}.json"
        expected_file.write_text(json.dumps(expected(provider)), encoding="utf-8")
        argv = [
            "script",
            f"--provider={provider}",
            f"--api-url={self.url}/{provider}",
            f"--token-file={self.tmp / 'token'}",
            "--plain-http-host=127.0.0.1",
            f"--expected={expected_file}",
            "--tag=infinito-git-settings",
            "--timeout=5",
        ]
        out = io.StringIO()
        with (
            unittest.mock.patch("sys.argv", argv),
            unittest.mock.patch.object(git_core, "syslog"),
            contextlib.redirect_stdout(out),
        ):
            script.main()
        return [json.loads(line) for line in out.getvalue().splitlines()]

    def test_matching_settings_report_only_what_the_provider_cannot(self):
        for provider, unsupported in UNSUPPORTED.items():
            with self.subTest(provider=provider):
                events = self.run_cli(provider)
                summary, findings = events[-1], events[:-1]
                self.assertEqual(
                    {(e["gs_check"], e["gs_field"]) for e in findings},
                    unsupported,
                )
                self.assertLessEqual({e["gs_kind"] for e in findings}, {"unsupported"})
                self.assertEqual(
                    (summary["gs_provider"], summary["gs_drift"], summary["gs_errors"]),
                    (provider, "0", "0"),
                )
                self.assertEqual(summary["gs_unsupported"], str(len(unsupported)))

    def test_a_drifted_collaborator_is_reported_per_provider(self):
        for provider in UNSUPPORTED:
            with self.subTest(provider=provider):
                drifted = dict(ANSWERS[provider])
                if provider == "github":
                    drifted[f"repos/{ORG}/core/collaborators"] = [
                        {"login": "bob", "role_name": "admin"}
                    ]
                elif provider == "gitea":
                    drifted[f"repos/{ORG}/core/collaborators/bob/permission"] = {
                        "permission": "admin"
                    }
                else:
                    drifted[f"projects/{ORG}/core/members"] = [
                        {"username": "bob", "access_level": 40}
                    ]
                with unittest.mock.patch.dict(ANSWERS, {provider: drifted}):
                    events = self.run_cli(provider)
                drift = [e for e in events if e["gs_kind"] == "drift"]
                self.assertEqual(
                    [(e["gs_check"], e["gs_field"]) for e in drift],
                    [("collaborators", "bob")],
                )
                self.assertEqual(events[-1]["gs_drift"], "1")


if __name__ == "__main__":
    unittest.main()
