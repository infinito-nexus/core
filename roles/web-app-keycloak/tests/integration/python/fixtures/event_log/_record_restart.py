"""Stand-in for the restart of Keycloak.

Args:
    argv[1]: the env file Keycloak would start with.

Environment:
    PROBE_JOURNAL: file the restart and that env file are appended to.
"""

import json
import os
import sys
from pathlib import Path

with Path(sys.argv[1]).open(encoding="utf-8") as env:
    entry = {"event": "restart", "env": env.read()}
with Path(os.environ["PROBE_JOURNAL"]).open("a", encoding="utf-8") as journal:
    journal.write(json.dumps(entry) + "\n")
