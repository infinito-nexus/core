#!/usr/bin/env python3
"""A Mattermost server behind the arguments of curl.

Args:
    STUB_ANSWERS: JSON object, ``<method> <url without query>`` to the raw answer.
    STUB_LOG: file that receives one JSON line per call: its ``argv``, its
        ``request``, the ``headers`` and the ``body`` it sent, with ``@-`` read
        from stdin.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path


def values(args: list[str], option: str) -> list[str]:
    return [args[at + 1] for at, arg in enumerate(args) if arg == option]


args = sys.argv[1:]
stdin = sys.stdin.buffer.read().decode() if "@-" in args else ""
method = "POST" if "POST" in values(args, "-X") else "GET"
url = next(arg for arg in args if arg.startswith("http"))
request = f"{method} {url.partition('?')[0]}"
sent = {
    name: [stdin if value == "@-" else value for value in values(args, option)]
    for name, option in (("headers", "-H"), ("body", "-d"))
}
with Path(os.environ["STUB_LOG"]).open("a", encoding="utf-8") as log:
    log.write(json.dumps({"argv": args, "request": request, **sent}) + "\n")
answers = json.loads(os.environ["STUB_ANSWERS"])
if request not in answers:
    sys.stderr.write(f"curl: (7) no answer for {request}\n")
    sys.exit(7)
sys.stdout.buffer.write(answers[request].encode())
