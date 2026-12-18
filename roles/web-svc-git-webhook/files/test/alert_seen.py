"""Check whether the manager raised a rule for one delivery.

Args:
    argv[1]: the manager's alerts.json.
    argv[2]: the delivery ID.
    argv[3]: the rule ID.

Exit codes:
    0: an alert of that rule carries the delivery in its full_log.
    1: none yet.
"""

import json
import sys
from pathlib import Path

path, delivery, rule = sys.argv[1:4]
with Path(path).open(encoding="utf-8", errors="replace") as alerts:
    for line in alerts:
        if delivery in line and f'"id":"{rule}"' in line:
            alert = json.loads(line)
            if alert["rule"]["id"] == rule and delivery in alert.get("full_log", ""):
                sys.exit(0)
sys.exit(1)
