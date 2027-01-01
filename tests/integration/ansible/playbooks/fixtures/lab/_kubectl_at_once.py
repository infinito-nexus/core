#!/usr/bin/env python3
"""A stand-in for kubectl that keeps the pods it is given and says how they end.

Env:
    STAND_IN_STATE: the folder it keeps them in.
    STAND_IN_STEP: the name of the first step of the app.
    STAND_IN_WAITS: how a pod with that step ends, ``never`` when the step fails.
    STAND_IN_RUSHES: how a pod without it ends.
"""

import json
import os
import sys
from pathlib import Path

asked = sys.argv[1:]
kept = Path(os.environ["STAND_IN_STATE"]) / "pods"
kept.mkdir(exist_ok=True)

if asked[0] == "create":
    pod = json.load(sys.stdin)
    (kept / pod["metadata"]["name"]).write_text(json.dumps(pod))
elif asked[1] == "deployment,daemonset":
    step = {
        "name": os.environ["STAND_IN_STEP"],
        "image": "shell:1",
        "resources": {},
        "securityContext": {"runAsUser": 65534},
    }
    print(json.dumps(step))
elif asked[0] == "get":
    label = asked[asked.index("--selector") + 1].partition("=")[2]
    found = []
    for path in sorted(kept.iterdir()):
        pod = json.loads(path.read_text())  # nocheck: cache-read
        if pod["metadata"]["labels"]["proof"] != label:
            continue
        waits = bool(pod["spec"]["initContainers"])
        code = os.environ["STAND_IN_WAITS" if waits else "STAND_IN_RUSHES"]
        state = (
            {"waiting": {"reason": "PodInitializing"}}
            if code == "never"
            else {"terminated": {"exitCode": int(code)}}
        )
        phase = "Succeeded" if code == "0" else "Failed"
        found.append(
            {"status": {"phase": phase, "containerStatuses": [{"state": state}]}}
        )
    print(json.dumps({"items": found}))
