"""Check the Gitea and GitLab settings checks' output.

Each must report no drift, no failed check, and exactly the settings its
provider cannot report as unsupported.

Args:
    argv[1]: the directory holding ``gitea.out`` and ``gitlab.out``.

Exit codes:
    0: both outputs match.
    1: one does not; its events are on stderr.
"""

import json
import sys
from pathlib import Path

directory = sys.argv[1]
expected = {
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
for forge, unsupported in expected.items():
    with Path(f"{directory}/{forge}.out").open(encoding="utf-8") as handle:
        events = [json.loads(line) for line in handle]
    summary, findings = events[-1], events[:-1]
    got = {
        (event["gs_check"], event["gs_field"])
        for event in findings
        if event["gs_kind"] == "unsupported"
    }
    others = [event for event in findings if event["gs_kind"] != "unsupported"]
    if (
        got != unsupported
        or others
        or summary["gs_drift"] != "0"
        or summary["gs_errors"] != "0"
        or summary["gs_unsupported"] != str(len(unsupported))
    ):
        sys.exit(f"{forge}: {events}")
    print(
        f"PASS: settings check {forge}: 0 drift, 0 failed checks, "
        f"{len(unsupported)} unsupported settings reported"
    )
