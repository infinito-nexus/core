"""Host-local GitHub API stub for the settings check.

The second path segment picks the state: ``match-…`` answers the expected
state, ``drift-…`` a drifted one, ``fail-…`` a rejected token on the
organization and a rate limit on the collaborators. Writes its port to a file
once it listens.

Args:
    argv[1]: the file the port is written to.
    argv[2]: the default branch.
"""

import base64
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

PORT_FILE, BRANCH = sys.argv[1], sys.argv[2]
WORKFLOW = base64.b64encode(b"on:\n  pull_request_target:\n").decode()
RULES = [
    {"type": "deletion"},
    {"type": "non_fast_forward"},
    {"type": "required_signatures"},
    {
        "type": "pull_request",
        "parameters": {
            "required_approving_review_count": 2,
            "require_code_owner_review": True,
            "dismiss_stale_reviews_on_push": True,
        },
    },
]


def answer(path):
    parts = urlsplit(path).path.strip("/").split("/")
    mode = parts[1].split("-", 1)[0]
    drift = mode == "drift"
    if parts[0] == "orgs":
        if mode == "fail":
            return 401, {"message": "Bad credentials"}, {}
        return 200, [{"login": "owner"}] + ([{"login": "mallory"}] if drift else []), {}
    rest = "/".join(parts[3:])
    workflows = [
        {
            "type": "file",
            "name": "entry-cancel-superseded.yml",
            "path": ".github/workflows/entry-cancel-superseded.yml",
        }
    ]
    if drift:
        workflows.append(
            {
                "type": "file",
                "name": "call-lint.yml",
                "path": ".github/workflows/call-lint.yml",
            }
        )
    if rest == "collaborators" and mode == "fail":
        return (
            403,
            {"message": "API rate limit exceeded"},
            {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1"},
        )
    answers = {
        "": {"default_branch": BRANCH},
        f"rules/branches/{BRANCH}": RULES[:2] if drift else RULES,
        "collaborators": [{"login": "bob", "role_name": "admin" if drift else "write"}],
        "keys": [{"id": 8, "title": "deploy", "read_only": False}]
        if drift
        else [{"id": 7, "title": "deploy", "read_only": True}],
        "actions/permissions": {"enabled": True, "allowed_actions": "all"},
        "actions/permissions/workflow": {
            "default_workflow_permissions": "write" if drift else "read",
            "can_approve_pull_request_reviews": False,
        },
        "contents/.github/workflows": workflows,
        "contents/.github/workflows/entry-cancel-superseded.yml": {"content": WORKFLOW},
        "contents/.github/workflows/call-lint.yml": {"content": WORKFLOW},
        "secret-scanning/alerts": [{"number": 1}] if drift else [],
        "dependabot/alerts": [{"number": 1}, {"number": 2}] if drift else [],
    }
    if rest not in answers:
        return (
            404,
            {
                "message": "Branch not protected"
                if rest.endswith("/protection")
                else "Not Found"
            },
            {},
        )
    return 200, answers[rest], {}


class Stub(BaseHTTPRequestHandler):
    def do_GET(self):
        status, payload, headers = answer(self.path)
        body = json.dumps(payload).encode()
        self.send_response(status)
        for name, value in {
            "Content-Type": "application/json",
            "Content-Length": str(len(body)),
            **headers,
        }.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        return


server = ThreadingHTTPServer(("127.0.0.1", 0), Stub)
with Path(PORT_FILE).open("w", encoding="utf-8") as port_file:
    port_file.write(str(server.server_address[1]))
server.serve_forever()
