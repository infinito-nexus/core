"""Write audit records the way the Mattermost server does.

Args:
    stdin: a JSON list of pairs, the id of an audit level and an audit record.

Environment:
    MM_EXPERIMENTALAUDITSETTINGS_ADDITIONAL: the one audit target of the server.
"""

import json
import os
import sys

[target] = json.loads(os.environ["MM_EXPERIMENTALAUDITSETTINGS_ADDITIONAL"]).values()
options = {"max_size": 100, **target["options"]}
reach = {"file": open}[target["type"]]
form = {"json": json.dumps}[target["format"]]
wanted = {level["id"] for level in target["levels"]}
size = 0
for level, record in json.load(sys.stdin):
    if level not in wanted:
        continue
    size += 1
    if size > options["max_size"]:
        size = 0
        print("Audit Error: can't rename log file")
        continue
    try:
        with reach(options["filename"], "a") as audit:
            audit.write(form(record) + "\n")
    except OSError as error:
        print("Audit Error", error.strerror)
print("signed in", flush=True)
