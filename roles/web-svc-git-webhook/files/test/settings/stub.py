"""
Args:
    argv[1]: the file the port is written to once the stub listens.
    argv[2]: the default branch.

Outputs:
    HTTP: a host-local GitHub API for the settings check; the second path segment picks the state: ``match-…`` answers the expected state, ``drift-…`` a drifted one, ``fail-…`` a rejected token on the organization and a rate limit on the collaborators.
"""

import base64
import sys
from urllib.parse import urlsplit

from server import serve_on_free_port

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
RATE_LIMITED = (
    403,
    {"message": "API rate limit exceeded"},
    {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1"},
)
BAD_CREDENTIALS = (401, {"message": "Bad credentials"}, {})


def workflows(drift):
    names = ["entry-cancel-superseded.yml", *(["call-lint.yml"] if drift else [])]
    return [
        {"type": "file", "name": name, "path": f".github/workflows/{name}"}
        for name in names
    ]


def repository(drift):
    """
    Args:
        drift: answer the drifted state instead of the expected one.

    Returns:
        Path below ``/repos/<org>/<repo>/`` to its answer.
    """
    key = (
        {"id": 8, "title": "deploy", "read_only": False}
        if drift
        else {"id": 7, "title": "deploy", "read_only": True}
    )
    return {
        "": {"default_branch": BRANCH},
        f"rules/branches/{BRANCH}": RULES[:2] if drift else RULES,
        "collaborators": [{"login": "bob", "role_name": "admin" if drift else "write"}],
        "keys": [key],
        "actions/permissions": {"enabled": True, "allowed_actions": "all"},
        "actions/permissions/workflow": {
            "default_workflow_permissions": "write" if drift else "read",
            "can_approve_pull_request_reviews": False,
        },
        "contents/.github/workflows": workflows(drift),
        "contents/.github/workflows/entry-cancel-superseded.yml": {"content": WORKFLOW},
        "contents/.github/workflows/call-lint.yml": {"content": WORKFLOW},
        "secret-scanning/alerts": [{"number": 1}] if drift else [],
        "dependabot/alerts": [{"number": 1}, {"number": 2}] if drift else [],
    }


def answer(path):
    parts = urlsplit(path).path.strip("/").split("/")
    mode = parts[1].split("-", 1)[0]
    if parts[0] == "orgs":
        if mode == "fail":
            return BAD_CREDENTIALS
        return (
            200,
            [{"login": "owner"}] + ([{"login": "mallory"}] if mode == "drift" else []),
            {},
        )
    rest = "/".join(parts[3:])
    if rest == "collaborators" and mode == "fail":
        return RATE_LIMITED
    answers = repository(mode == "drift")
    if rest in answers:
        return 200, answers[rest], {}
    missing = "Branch not protected" if rest.endswith("/protection") else "Not Found"
    return 404, {"message": missing}, {}


serve_on_free_port(answer, PORT_FILE)
