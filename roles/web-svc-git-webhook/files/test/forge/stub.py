"""Host-local Gitea and GitLab API stub for the settings check.

The first path segment picks the provider. Writes its port to a file once it
listens.

Args:
    argv[1]: the file the port is written to.
    argv[2]: the default branch.
"""

import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

PORT_FILE, BRANCH = sys.argv[1], sys.argv[2]


def gitea(parts):
    path = "/".join(parts)
    org = parts[1] if len(parts) > 1 else ""
    answers = {
        f"orgs/{org}/teams": [{"id": 1, "name": "Owners"}],
        "teams/1/members": [{"login": "owner"}],
        f"repos/{org}/core": {"default_branch": BRANCH},
        f"repos/{org}/core/branch_protections": [
            {
                "rule_name": BRANCH,
                "require_signed_commits": True,
                "required_approvals": 2,
                "dismiss_stale_approvals": True,
                "enable_force_push": False,
            }
        ],
        f"repos/{org}/core/collaborators": [{"login": "bob"}],
        f"repos/{org}/core/collaborators/bob/permission": {"permission": "write"},
        f"repos/{org}/core/keys": [{"id": 7, "title": "deploy", "read_only": True}],
        f"repos/{org}/core/contents/.github/workflows": [],
    }
    return answers.get(path)


def gitlab(parts):
    path = "/".join(parts)
    group = parts[1] if len(parts) > 1 else ""
    project = f"{group.split(chr(37))[0]}%2Fcore" if parts[0] == "projects" else ""
    answers = {
        f"groups/{group}/members": [{"username": "owner", "access_level": 50}],
        f"projects/{project}": {"default_branch": BRANCH},
        f"projects/{project}/protected_branches/{BRANCH}": {
            "allow_force_push": False,
            "code_owner_approval_required": True,
        },
        f"projects/{project}/approvals": {
            "approvals_before_merge": 2,
            "reset_approvals_on_push": True,
        },
        f"projects/{project}/members": [{"username": "bob", "access_level": 30}],
        f"projects/{project}/deploy_keys": [
            {"id": 7, "title": "deploy", "can_push": False}
        ],
    }
    return answers.get(path)


class Stub(BaseHTTPRequestHandler):
    def do_GET(self):
        provider, *parts = urlsplit(self.path).path.strip("/").split("/")
        payload = (gitea if provider == "gitea" else gitlab)(parts)
        status = 200 if payload is not None else 404
        body = json.dumps(
            payload if payload is not None else {"message": "Not Found"}
        ).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        return


server = ThreadingHTTPServer(("127.0.0.1", 0), Stub)
with Path(PORT_FILE).open("w", encoding="utf-8") as port_file:
    port_file.write(str(server.server_address[1]))
server.serve_forever()
