"""
Outputs:
    stdout: a synthetic GitHub webhook payload.

Args:
    argv[1]: the case: an event name, or ``push-forced``, ``push-deleted`` or ``push-workflow``.
    argv[2]: the repository's default branch.
    argv[3]: the commit SHA a push carries.
    argv[4]: the test run ID, carried in the body so a later run is not refused as a replay of an earlier one by its body digest.
"""

import json
import sys

event, branch, sha, run = sys.argv[1:5]
repo = {"full_name": "infinito-nexus/core", "default_branch": branch}
sender = {"login": "octocat"}
payloads = {
    "ping": {
        "zen": "Keep it logically awesome.",
        "repository": repo,
        "sender": sender,
    },
    "push-forced": {
        "ref": f"refs/heads/{branch}",
        "forced": True,
        "deleted": False,
        "created": False,
        "before": "a" * 40,
        "after": sha,
        "repository": repo,
        "sender": sender,
        "commits": [
            {
                "id": sha,
                "distinct": True,
                "added": [],
                "modified": ["README.md"],
                "removed": [],
            }
        ],
    },
    "push-deleted": {
        "ref": f"refs/heads/{branch}",
        "forced": False,
        "deleted": True,
        "created": False,
        "before": "a" * 40,
        "after": "0" * 40,
        "repository": repo,
        "sender": sender,
        "commits": [],
    },
    "push-workflow": {
        "ref": f"refs/heads/{branch}",
        "forced": False,
        "deleted": False,
        "created": False,
        "before": "a" * 40,
        "after": sha,
        "repository": repo,
        "sender": sender,
        "commits": [
            {
                "id": sha,
                "distinct": True,
                "added": [],
                "removed": [],
                "modified": [".github/workflows/call-lint.yml"],
            }
        ],
    },
    "branch_protection_rule": {
        "action": "deleted",
        "rule": {"name": branch},
        "repository": repo,
        "sender": sender,
    },
    "repository_ruleset": {
        "action": "edited",
        "repository_ruleset": {"name": "protect-main", "enforcement": "disabled"},
        "repository": repo,
        "sender": sender,
    },
    "member": {
        "action": "added",
        "member": {"login": "mallory"},
        "changes": {"permission": {"to": "admin"}},
        "repository": repo,
        "sender": sender,
    },
    "organization": {
        "action": "member_added",
        "membership": {"user": {"login": "mallory"}, "role": "admin"},
        "sender": sender,
    },
    "deploy_key": {
        "action": "created",
        "key": {"title": "deploy", "read_only": False},
        "repository": repo,
        "sender": sender,
    },
    "secret_scanning_alert": {
        "action": "created",
        "alert": {
            "number": 3,
            "secret_type": "github_personal_access_token",
            "html_url": "https://github.example/infinito-nexus/core/security/secret-scanning/3",
        },
        "repository": repo,
        "sender": sender,
    },
    "dependabot_alert": {
        "action": "created",
        "alert": {
            "number": 7,
            "security_advisory": {"severity": "high"},
            "dependency": {"package": {"name": "requests"}},
            "html_url": "https://github.example/infinito-nexus/core/security/dependabot/7",
        },
        "repository": repo,
        "sender": sender,
    },
}
sys.stdout.write(json.dumps({**payloads[event], "test_run": run}))
