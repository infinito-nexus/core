#!/usr/bin/env python3
"""
Args:
    FAKE_STACK: JSON file, the ids of the running services per stack. A stack that
        was removed still shows one container the first time somebody looks.
    FAKE_CONTAINER_CALLS: file every call but ``exec`` is added to, one JSON list
        each.
    FAKE_MANAGER: JSON file, the ``container`` of the manager, the ``port`` of
        its Server API and the ``agents`` it lists.
"""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

from tests.utils.wazuh.api import exec_call, run_in_manager

LEAVING = "leaving"


def _stacks():
    with Path(os.environ["FAKE_STACK"]).open(encoding="utf-8") as file:
        return json.load(file)


def _keep(stacks):
    Path(os.environ["FAKE_STACK"]).write_text(json.dumps(stacks), encoding="utf-8")


def _stack_of(given, program):
    parser = argparse.ArgumentParser(prog=program)
    parser.add_argument("--quiet", action="store_true", required=True)
    parser.add_argument("--filter", required=True)
    label = parser.parse_args(given).filter
    return label.removeprefix("label=com.docker.stack.namespace=")


def _services(given):
    print("\n".join(_stacks().get(_stack_of(given, "container service ls"), [])))
    return 0


def _remove_stack(given):
    parser = argparse.ArgumentParser(prog="container stack rm")
    parser.add_argument("stack")
    stacks = _stacks()
    left = stacks.pop(parser.parse_args(given).stack)
    _keep({**stacks, LEAVING: left[:1]})
    return 0


def _containers(given):
    if "--quiet" in given:
        _stack_of(given, "container ps")
        stacks = _stacks()
        print("\n".join(stacks.pop(LEAVING, [])))
        _keep(stacks)
    return 0


def _networks(given):
    _stack_of(given, "container network ls")
    return 0


def _sources(mounts):
    fields = [
        dict(part.partition("=")[::2] for part in mount.split(",")) for mount in mounts
    ]
    return {field["target"].rstrip("/"): field["source"] for field in fields}


def _run(given):
    parser = argparse.ArgumentParser(prog="container run")
    parser.add_argument("--rm", action="store_true", required=True)
    parser.add_argument("--network", choices=["none"], required=True)
    parser.add_argument("--name", required=True)
    parser.add_argument("--entrypoint", required=True)
    parser.add_argument("--env", action="append", required=True)
    parser.add_argument("--mount", action="append", required=True)
    parser.add_argument("image")
    parser.add_argument("arguments", nargs=argparse.REMAINDER)
    run = parser.parse_args(given)
    sources = _sources(run.mount)
    inside = [sources.get(word, word) for word in (run.entrypoint, *run.arguments)]
    environment = dict(pair.split("=", 1) for pair in run.env)
    return subprocess.run(
        ["bash", *inside], env={"PATH": os.environ["PATH"], **environment}, check=False
    ).returncode


def _exec(given):
    call = exec_call(given)
    with Path(os.environ["FAKE_MANAGER"]).open(encoding="utf-8") as file:
        manager = json.load(file)
    if (call.container, call.command[1:]) != (manager["container"], ["-"]):
        print(f"no {call.command} in {call.container}", file=sys.stderr)
        return 1
    run_in_manager(call, manager["agents"], manager["port"])
    return 0


def main() -> int:
    given = sys.argv[1:]
    if given[0] == "exec":
        return _exec(given[1:])
    with Path(os.environ["FAKE_CONTAINER_CALLS"]).open("a", encoding="utf-8") as calls:
        calls.write(json.dumps(given) + "\n")
    for words, answer in (
        (["service", "ls"], _services),
        (["stack", "rm"], _remove_stack),
        (["network", "ls"], _networks),
        (["ps"], _containers),
        (["run"], _run),
    ):
        if given[: len(words)] == words:
            return answer(given[len(words) :])
    if given[0] == "pull":
        return 0
    print(f"container knows no {given}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
