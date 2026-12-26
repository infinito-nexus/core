#!/usr/bin/env python3
"""Stand-in for the ``container`` command, in front of one Keycloak.

Environment:
    PROBE_REALM: the realm it answers for.
    PROBE_REALM_ID: the id that realm has.
    PROBE_JOURNAL: file every admin sign-in is appended to.
"""

import json
import os
import sys
from pathlib import Path

joined = " ".join(sys.argv[1:])
if sys.argv[1] == "inspect":
    print("healthy" if "Health" in joined else "true")
elif f"get realms/{os.environ['PROBE_REALM']}" in joined:
    print(json.dumps({"id": os.environ["PROBE_REALM_ID"]}))
elif "config credentials" in joined:
    with Path(os.environ["PROBE_JOURNAL"]).open("a", encoding="utf-8") as journal:
        journal.write(json.dumps({"event": "login"}) + "\n")
