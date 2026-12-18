"""Check the GitHub settings check's output for the match, drift and fail states.

Args:
    argv[1]: the directory holding ``<state>.out``.
    argv[2]: the run ID.

Exit codes:
    0: each state logged its expected drift, errors and number of findings.
    1: a state did not; its events are on stderr.
"""

import json
import sys
from pathlib import Path

directory, run = sys.argv[1:3]
expected = {"match": ("0", "0", 0), "drift": ("12", "0", 12), "fail": ("0", "2", 2)}
for mode, (drift, errors, findings) in expected.items():
    with Path(f"{directory}/{mode}.out").open(encoding="utf-8") as handle:
        events = [json.loads(line) for line in handle]
    summary = events[-1]
    wanted = {
        "gs_kind": "run",
        "gs_provider": "github",
        "gs_scope": f"{mode}-{run}",
        "gs_drift": drift,
        "gs_errors": errors,
        "gs_unsupported": "0",
    }
    if summary != wanted or len(events) - 1 != findings:
        sys.exit(f"{mode}: {events}")
    print(f"PASS: settings check {mode}: {drift} drift, {errors} failed checks")
