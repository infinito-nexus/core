#!/usr/bin/env python3
"""Stands in for ``container exec … curl`` into Stalwart and keeps its settings.

``$STUB_ROOT/settings.json`` holds the objects by type and under ``unreachable``
the issuers that do not answer: a reload opens every OIDC directory, so with one
of them in the settings curl gives up. Every call lands in ``$STUB_ROOT/calls``.
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

CURL_TIMEOUT = 28


def _set(settings: dict, kind: str, arguments: dict) -> dict:
    held = settings[kind]
    for key, patch in (arguments.get("update") or {}).items():
        target = next(item for item in held if item["id"] == key)
        target.update(patch)
        settings[kind] = held = [
            {name: value for name, value in item.items() if value is not None}
            for item in held
        ]
    refused = {}
    for key in arguments.get("destroy") or []:
        if any(item.get("directoryId") == key for item in settings["Authentication"]):
            refused[key] = {"type": "objectIsLinked"}
        else:
            settings[kind] = [item for item in settings[kind] if item["id"] != key]
    return {"notDestroyed": refused or None}


def _reloads(settings: dict) -> bool:
    return not any(
        directory.get("issuerUrl") in settings["unreachable"]
        for directory in settings["Directory"]
    )


def main() -> int:
    root = Path(os.environ["STUB_ROOT"])
    store = root / "settings.json"
    settings = json.loads(
        store.read_text(
            encoding="utf-8"
        )  # nocheck: cache-read  every call of the stand-in changes the file
    )
    body = re.search(r"^data-binary = (.*)$", sys.stdin.read(), re.MULTILINE)
    responses = []
    with (root / "calls").open("a", encoding="utf-8") as calls:
        for method, arguments, call in json.loads(json.loads(body[1]))["methodCalls"]:
            calls.write(f"{method}\n")
            kind, verb = method.removeprefix("x:").split("/")
            if kind == "Action" and not _reloads(settings):
                return CURL_TIMEOUT
            answer = {}
            if verb == "get":
                answer = {"list": settings[kind]}
            elif kind != "Action":
                answer = _set(settings, kind, arguments)
            responses.append([method, answer, call])
    store.write_text(json.dumps(settings), encoding="utf-8")
    print(json.dumps({"methodResponses": responses}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
