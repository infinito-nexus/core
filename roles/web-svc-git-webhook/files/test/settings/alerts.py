"""Wait until every settings finding of this run raised its rule.

Drift raises SETTINGS_DRIFT_RULE, an enabled pull_request_target
SETTINGS_PRT_RULE, a failed check SETTINGS_FAILED_RULE and an unsupported
setting SETTINGS_UNSUPPORTED_RULE; the matching state must raise nothing.

Args:
    argv[1]: the manager's alerts.json.
    argv[2]: the directory holding the check outputs.
    argv[3]: the run ID.
    argv[4]: seconds to wait.

Environment:
    SETTINGS_DRIFT_RULE, SETTINGS_PRT_RULE, SETTINGS_FAILED_RULE, SETTINGS_UNSUPPORTED_RULE: the rule IDs.
    SLEEP_SECONDS: seconds between two reads.

Exit codes:
    0: every finding raised its rule and the matching state raised none.
    1: a finding has no alert at the deadline, or the matching state raised one.
"""

import json
import os
import sys
import time
from pathlib import Path

alerts, directory, run, timeout = (
    sys.argv[1],
    sys.argv[2],
    sys.argv[3],
    int(sys.argv[4]),
)
wanted = []
for mode in ("drift", "fail", "gitea", "gitlab"):
    with Path(f"{directory}/{mode}.out").open(encoding="utf-8") as handle:
        for line in handle:
            event = json.loads(line)
            if event["gs_kind"] == "drift":
                prt = (
                    event["gs_check"] == "pull_request_target"
                    and event["gs_actual"] == "present"
                )
                rule = os.environ["SETTINGS_PRT_RULE" if prt else "SETTINGS_DRIFT_RULE"]
            elif event["gs_kind"] == "error":
                rule = os.environ["SETTINGS_FAILED_RULE"]
            elif event["gs_kind"] == "unsupported":
                rule = os.environ["SETTINGS_UNSUPPORTED_RULE"]
            else:
                continue
            wanted.append((rule, event))


def seen():
    found, stray = [], []
    with Path(alerts).open(encoding="utf-8", errors="replace") as lines:
        for line in lines:
            if run not in line:
                continue
            try:
                alert = json.loads(line)
            except ValueError:
                continue
            full_log = alert.get("full_log", "")
            if "{" not in full_log:
                continue
            try:
                event = json.loads(full_log[full_log.index("{") :])
            except ValueError:
                continue
            found.append((alert["rule"]["id"], event))
            if event.get("gs_scope", "").startswith(f"match-{run}"):
                stray.append(event)
    return found, stray


deadline = time.time() + timeout
while True:
    found, stray = seen()
    missing = [item for item in wanted if item not in found]
    if not missing or time.time() > deadline:
        break
    time.sleep(int(os.environ["SLEEP_SECONDS"]))
if stray:
    sys.exit(f"the matching settings raised alerts: {stray}")
if missing:
    sys.exit(f"no alert for: {missing}")
for rule, event in wanted:
    print(
        f"PASS: rule {rule} for {event['gs_scope']} {event['gs_check']} "
        f"{event.get('gs_field', event.get('gs_reason'))}"
    )
