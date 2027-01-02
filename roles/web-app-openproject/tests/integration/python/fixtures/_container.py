#!/usr/bin/env python3
"""Env:
    STUB_ROOT: folder whose file ``calls`` gets the order of each call.
    OPENPROJECT_SYNC, TAIGA_INTEGRATION: the order, whichever application is called.

Output:
    What the called program prints: whether it changed something, and who is who.
"""

import json
import os
import sys
from pathlib import Path

sys.stdin.read()
order = json.loads(
    os.environ.get("OPENPROJECT_SYNC") or os.environ["TAIGA_INTEGRATION"]
)
with Path(os.environ["STUB_ROOT"], "calls").open("a", encoding="utf-8") as calls:
    calls.write(json.dumps(order) + "\n")
people = {person["username"]: person["id"] for person in order["people"]}
print(json.dumps({"changed": False, "people": people}))
