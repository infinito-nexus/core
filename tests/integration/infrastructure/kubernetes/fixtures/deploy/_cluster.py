#!/usr/bin/env python3
"""A cluster in one file, for the commands the deploy of an engine runs."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

FOLDER = Path(__file__).resolve().parent
STATE = FOLDER / "state.json"
NAME = "GENERATION"
RUNNING = ("StatefulSet", "DaemonSet")


def note(line: str) -> None:
    with (FOLDER / "calls").open("a", encoding="utf-8") as calls:
        calls.write(f"{line}\n")


def apply(state: dict) -> None:
    given = json.load(sys.stdin)
    items = [*given["base"], *(item for wave in given["waves"] for item in wave)]
    (workload,) = [item for item in items if item["kind"] == "StatefulSet"]
    (container,) = workload["spec"]["template"]["spec"]["containers"][:1]
    directory = {item["name"]: item.get("value") for item in container["env"]}.get(NAME)
    note(f"apply {directory or ''}".strip())
    state["held"] = [item for item in items if item["kind"] in RUNNING]
    if directory:
        state["answers"] = {name: [directory] for name in state["answers"]}


def execute(state: dict, words: list[str]) -> int:
    pod = next(word for word in words if not word.startswith("-"))
    command = words[words.index("--") + 1 :]
    if pod not in state["answers"]:
        return 1
    names = state["answers"][pod]
    if command[1].endswith("state.sh"):
        print(*names, "end", sep="\n")
        return 0
    _shell, _program, directory, checksum = command
    if hashlib.sha256(sys.stdin.buffer.read()).hexdigest() != checksum:
        return 1
    note(f"load {pod} {directory}")
    names.append(directory)
    return 0


def main() -> int:
    state = json.loads(STATE.read_text())  # nocheck: cache-read  it changes
    verb, *words = sys.argv[1:] or ["apply"]
    code = 0
    if Path(sys.argv[0]).name != "kubectl":
        apply(state)
    elif verb == "get":
        asked = words[0].split(",")
        found = [item for item in state["held"] if f"{item['kind'].lower()}s" in asked]
        print(json.dumps({"items": found}))
        if state["restored"]:
            text = json.dumps(state["held"])
            state["held"] = json.loads(text.replace(*state["restored"]))
    elif verb == "exec":
        code = execute(state, words)
    else:
        note(" ".join([verb, *(word for word in words if not word.startswith("-"))]))
    STATE.write_text(json.dumps(state), encoding="utf-8")
    return code


if __name__ == "__main__":
    sys.exit(main())
