#!/usr/bin/env python3
"""The Nexus the bootstrap reaches through curl, started under curl's name.

Environment:
    STUB_LOG: file that receives one JSON object per request.
    STUB_ADMIN: file with the password the admin account has.
    STUB_STATUS: JSON object, ``<METHOD> <route>`` to the HTTP status Nexus
        answers it with; every other request succeeds.
    STUB_REFUSALS: file with the number of connections refused before Nexus is up.
    STUB_TASKS: file with a JSON object, the type of each scheduled task to its name.
    STUB_CREATION: JSON object, the result Nexus answers a task creation with.
    STUB_CREATED: JSON object like STUB_TASKS, the tasks a creation adds.
    STUB_CONTAINER: the container curl runs in, unset on the host.
"""

import json
import os
import re
import sys
from pathlib import Path

VALUED = ("-X", "--data", "-w", "-o", "-K")


def options():
    """
    Returns:
        The options of this call as a mapping, those of the config on stdin
        included under their long names and -H as a list, and the URL.
    """
    given, url = {"flags": "", "-X": "GET", "--data": "null", "-H": []}, ""
    words = iter(sys.argv[1:])
    for word in words:
        if word == "-H":
            given[word].append(next(words))
        elif word in VALUED:
            given[word] = next(words)
        elif word.startswith("-"):
            given["flags"] += word
        else:
            url = word
    if given.get("-K") == "-":
        for line in sys.stdin.read().splitlines():
            name, value = re.fullmatch(r'(\S+) = "(.*)"', line).groups()
            given[name] = re.sub(r"\\(.)", r"\1", value)
    return given, url


def refused():
    left = Path(os.environ["STUB_REFUSALS"])
    count = int(left.read_text())  # nocheck: cache-read tempdir
    if count:
        left.write_text(str(count - 1))
    return count > 0


def body_of(route):
    """
    Args:
        route: the path and query of the request.

    Returns:
        The scheduled tasks of the type a task query names, the result of a
        task creation, else nothing.
    """
    file = Path(os.environ["STUB_TASKS"])
    tasks = json.loads(file.read_text())  # nocheck: cache-read tempdir
    if "/v1/tasks?type=" in route:
        kind = route.partition("type=")[2]
        items = [{"id": "existing", "name": tasks[kind]}] if kind in tasks else []
        return json.dumps({"items": items}, separators=(", ", " : "))
    if route == "/extdirect":
        file.write_text(json.dumps(tasks | json.loads(os.environ["STUB_CREATED"])))
        result = json.loads(os.environ["STUB_CREATION"])
        return json.dumps({"tid": 1, "result": result}, separators=(",", ":"))
    return ""


def main():
    given, url = options()
    route = re.sub(r"^http://[^/]+/service", "", url)
    call = f"{given['-X']} {route}"
    if refused():
        return 7
    admin = Path(os.environ["STUB_ADMIN"])
    password = admin.read_text()  # nocheck: cache-read tempdir
    status = ({call: 204} | json.loads(os.environ["STUB_STATUS"]))[call]
    if route != "/rest/v1/status" and given.get("user") != f"admin:{password}":
        status = 401
    if status < 400 and route.endswith("/change-password"):
        admin.write_text(given["data-raw"])
    request = {
        "call": call,
        "status": status,
        "container": os.environ.get("STUB_CONTAINER"),
        "headers": given["-H"],
        "body": json.loads(given["--data"]),
    }
    with Path(os.environ["STUB_LOG"]).open("a", encoding="utf-8") as log:
        log.write(json.dumps(request) + "\n")
    if status >= 400 and "f" in given["flags"]:
        return 22
    sys.stdout.write(str(status) if "-w" in given else body_of(route))
    return 0


sys.exit(main())
