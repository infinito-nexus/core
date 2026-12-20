"""
Args:
    argv[1]: the file the reviewed expected state the settings check compares against is written to.
    argv[2]: the organization or group name.
    argv[3]: the provider, ``github``, ``gitea`` or ``gitlab``.
"""

import json
import sys
from pathlib import Path

path, organization, provider = sys.argv[1:4]
forge_specific = {
    "github": {
        "actions": {
            "enabled": True,
            "allowed_actions": "all",
            "default_workflow_permissions": "read",
            "can_approve_pull_request_reviews": False,
        },
        "pull_request_target": [".github/workflows/entry-cancel-superseded.yml"],
    },
    "gitea": {"actions": {"enabled": True}, "pull_request_target": []},
    "gitlab": {"actions": {"enabled": True}, "pull_request_target": []},
}[provider]
state = {
    "organization": organization,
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
            "collaborators": {"bob": "developer" if provider == "gitlab" else "write"},
            "deploy_keys": [{"id": 7, "title": "deploy", "read_only": True}],
            **forge_specific,
            "open_secret_scanning_alerts": 0,
            "open_dependabot_alerts": 0,
        }
    },
}
with Path(path).open("w", encoding="utf-8") as handle:
    json.dump(state, handle)
