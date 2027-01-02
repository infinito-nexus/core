#!/usr/bin/env python3
"""
Args:
    FAKE_WORLD: see ``_world.py``.
    FAKE_HOME: Directory of the agent.
    FAKE_ADDRESS: Address the host dials from.
"""

import argparse
import base64
import json
import os
import re
import secrets
import sys
from pathlib import Path

from _world import refuse, world


def _now(path: Path) -> str:
    with path.open(encoding="utf-8") as file:
        return file.read()


def _arguments():
    parser = argparse.ArgumentParser(prog="wazuh-agent-auth")
    parser.add_argument("--token-file", choices=["-"], required=True)
    parser.add_argument("--force-enroll", action="store_true")
    return parser.parse_args()


def main() -> int:
    given = _arguments()
    etc = Path(os.environ["FAKE_HOME"]) / "etc"
    config, keys = etc / "ossec.conf", etc / "client.keys"
    token = sys.stdin.read().strip()
    with world() as state:
        manager = state["manager"]
        state["calls"].append("wazuh-agent-auth")
        if state["unit"]["active"]:
            return refuse("wazuh-agentd is running", code=1)
        if keys.exists() and _now(keys).strip() and not given.force_enroll:
            return refuse("--force-enroll is missing, the host has a key", code=1)
        if os.environ["FAKE_ADDRESS"] not in state["firewall"]["agents_ipv4"]:
            return refuse("the manager does not answer", code=3)
        if token not in manager["tokens"]:
            return refuse("the manager rejected the token", code=2)
        name = re.search("<agent_name>(.*)</agent_name>", _now(config))[1]
        if any(agent["name"] == name for agent in manager["agents"]):
            return refuse(f"the manager lists {name} already", code=4)
        manager["tokens"].remove(token)
        manager["spent"].append(token)
        number = f"{len(manager['spent']):03}"
        manager["agents"].append(
            {"id": number, "name": name, "status": "never_connected"}
        )
        keys.write_text(f"{number} {name} any {secrets.token_hex(32)}\n")
        claim = json.loads(base64.b64decode(token))
        endpoint = f"<endpoint>{claim['address']}:{claim['port']}</endpoint>"
        config.write_text(re.sub(r"\s*<endpoint>.*</endpoint>", endpoint, _now(config)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
