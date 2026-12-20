"""
Args:
    argv[1]: the run ID.
    argv[2]: the direct push's commit.
    argv[3]: the merged push's commit.

Outputs:
    stdout: the journald records the throwaway receiver must log for Gitea and GitLab, as a JSON list.
"""

import json
import sys

run, direct, merged = sys.argv[1:4]
records = []
for forge in ("gitea", "gitlab"):
    records += [
        {
            "gh_kind": "delivery",
            "gh_provider": forge,
            "gh_delivery": f"test-{run}-{forge}-direct",
            "gh_event": "push",
            "gh_on_default_branch": "true",
            "gh_forced": "unsupported",
        },
        {
            "gh_kind": "direct_push",
            "gh_provider": forge,
            "gh_delivery": f"test-{run}-{forge}-direct",
            "gh_result": "no_pr",
            "gh_commits": direct,
        },
        {
            "gh_kind": "direct_push",
            "gh_provider": forge,
            "gh_delivery": f"test-{run}-{forge}-merged",
            "gh_result": "ok",
            "gh_commits": merged,
        },
        {
            "gh_kind": "rejected",
            "gh_provider": forge,
            "gh_delivery": f"test-{run}-{forge}-unsigned",
            "gh_reason": "unsigned",
        },
        {
            "gh_kind": "rejected",
            "gh_provider": forge,
            "gh_delivery": f"test-{run}-{forge}-signature",
            "gh_reason": "signature",
        },
        {"gh_kind": "unsupported", "gh_provider": forge, "gh_field": "push.forced"},
    ]
print(json.dumps(records))
