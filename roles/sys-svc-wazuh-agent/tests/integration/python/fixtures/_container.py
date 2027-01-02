#!/usr/bin/env python3
"""
Args:
    FAKE_WORLD: see ``_world.py``.
    FAKE_JOURNAL, FAKE_FIELD: see ``_host.py``.
"""

import argparse
import base64
import json
import sys
from pathlib import Path

from _host import FIELD, container, journal
from _world import node, refuse, world

from tests.utils.wazuh.api import exec_call, run_in_manager


def _token(command, manager):
    parser = argparse.ArgumentParser(prog="wazuh-manager-authd")
    parser.add_argument("--create-enrollment-token", action="store_true", required=True)
    parser.add_argument("--embed-ca", action="store_true", required=True)
    parser.add_argument("--max-uses", type=int, required=True)
    parser.add_argument("--ttl", required=True)
    parser.add_argument("--address", required=True)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--description", required=True)
    given = parser.parse_args(command)
    if given.address not in manager["names"]:
        return refuse(f"{given.address} is not in the certificate", code=1)
    claim = {
        "address": given.address,
        "port": given.port,
        "serial": len(manager["spent"]) + len(manager["tokens"]),
    }
    token = base64.b64encode(json.dumps(claim).encode()).decode()
    if not manager["forgetful"]:
        manager["tokens"].append(token)
    print(token)
    return 0


def _search(state, command):
    if not command[-1].endswith("/wazuh-events-v5-*/_search"):
        return refuse(f"the indexer knows no {command[-1]}", code=1)
    asked = json.load(sys.stdin)["query"]["bool"]["filter"]
    marker = next(part["match_phrase"] for part in asked if "match_phrase" in part)
    state["markers"].append(marker["message"])
    if state["indexer"]["code"] != 200:
        print(state["indexer"]["code"], end="")
        return 0
    found = {
        entry[FIELD] for entry in journal() if marker["message"] in entry["MESSAGE"]
    } - set(state["indexer"]["blind"])
    buckets = [{"key": name, "doc_count": 1} for name in sorted(found)]
    answer = {"aggregations": {"applications": {"buckets": buckets}}}
    print(f"{json.dumps(answer)}200", end="")
    return 0


def main() -> int:
    if sys.argv[1] in ("ps", "inspect"):
        with world() as state:
            here = state["containers"].get(node(), {})
        return container({"containers": here}, sys.argv[1:])
    if sys.argv[1] != "exec":
        return refuse(f"container knows no {sys.argv[1:]}", code=1)
    call = exec_call(sys.argv[2:])
    with world() as state:
        manager = state["manager"]
        if (node(), call.container) == (manager["host"], state["indexer"]["container"]):
            return _search(state, call.command)
        if (node(), call.container) != (manager["host"], manager["container"]):
            return refuse(f"no container {call.container} runs on {node()}", code=1)
        program = Path(call.command[0]).name
        state["calls"].append(f"container exec {program}")
        if program == "wazuh-manager-authd":
            return _token(call.command[1:], manager)
        if program != "python3" or call.command[1:] != ["-"]:
            return refuse(f"the container knows no {call.command}", code=127)
        if manager["silent"]:
            manager["silent"] -= 1
            return refuse("the Server API does not answer yet", code=1)
        run_in_manager(call, manager["agents"], manager["api_port"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
