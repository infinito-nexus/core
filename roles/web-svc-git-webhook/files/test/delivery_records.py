"""
Args:
    argv[1]: the run ID.
    argv[2]: the number N of accepted cases.
    argv[3:3+N]: the accepted cases.
    rest: the rejected deliveries, then as many outcomes (``<reason>:<rule>``).

Outputs:
    stdout: the journald records the deployed receiver must log for this run, as a JSON list.
"""

import json
import sys

run, count = sys.argv[1], int(sys.argv[2])
cases, rejected = sys.argv[3 : 3 + count], sys.argv[3 + count :]
deliveries, outcomes = rejected[: len(rejected) // 2], rejected[len(rejected) // 2 :]
records = [
    {
        "gh_kind": "delivery",
        "gh_delivery": f"test-{run}-{case}",
        "gh_event": case.split("-")[0],
    }
    for case in cases
]
records += [
    {
        "gh_kind": "rejected",
        "gh_delivery": f"test-{run}-{delivery}",
        "gh_reason": outcome.split(":")[0],
    }
    for delivery, outcome in zip(deliveries, outcomes, strict=True)
]
records.append(
    {
        "gh_kind": "direct_push",
        "gh_delivery": f"test-{run}-push-forced",
        "gh_result": "error",
    }
)
print(json.dumps(records))
