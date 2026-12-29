#!/usr/bin/env python3
"""
Args:
    FAKE_WORLD: see ``_world.py``.
    FAKE_HOME: Directory of the agent.
"""

import os
import re
import sys
from pathlib import Path

from _world import refuse, world

UNIT = "wazuh-agent"
FAULTS_SEEN_BY = {
    "full": {"other authority", "other name"},
    "certificate": {"other authority"},
    "none": set(),
}


def _setting(settings, section, name, default):
    inside = rf"<{section}>(?:(?!</{section}>).)*?<{name}>([^<]*)</{name}>"
    found = re.search(inside, settings, re.DOTALL)
    return found[1] if found else default


def _start(state):
    unit, manager = state["unit"], state["manager"]
    unit["active"] = True
    if unit["mute"]:
        return
    home = Path(os.environ["FAKE_HOME"])
    with (home / "etc/client.keys").open(encoding="utf-8") as keys:
        number = keys.read().split()[0]
    with (home / "etc/ossec.conf").open(encoding="utf-8") as config:
        settings = config.read()
    mode = _setting(settings, "ssl", "verification_mode", "none")
    if FAULTS_SEEN_BY[mode] & set(manager["certificate_faults"]):
        (home / "var/run/wazuh-agentd.state").write_text("status='pending'\n")
        return
    if _setting(settings, "active-response", "disabled", "no") != "yes":
        unit["obeyed"] += manager["orders"]
    known = [agent for agent in manager["agents"] if agent["id"] == number]
    if not manager["deaf"]:
        for agent in known:
            agent["status"] = "active"
    connected = "connected" if known else "pending"
    (home / "var/run/wazuh-agentd.state").write_text(f"status='{connected}'\n")


def _stop(state):
    state["unit"]["active"] = False


def _enable(state):
    state["unit"]["enabled"] = True


def _disable(state):
    state["unit"]["enabled"] = False


def _reload(_state):
    pass


def _show(unit, found):
    print(f"LoadState={'loaded' if found else 'not-found'}")
    print(f"ActiveState={'active' if unit['active'] else 'inactive'}")
    return 0


def _is_enabled(unit, _found):
    print("enabled" if unit["enabled"] else "disabled")
    return 0 if unit["enabled"] else 1


def _list(_unit, found):
    if found:
        print(f"{UNIT}.service enabled")
    return 0


CHANGES = {
    "start": _start,
    "stop": _stop,
    "enable": _enable,
    "disable": _disable,
    "daemon-reload": _reload,
}
READS = {"show": _show, "is-enabled": _is_enabled, "list-unit-files": _list}


def _change(state, command, found):
    if state["unit"]["broken"]:
        return refuse("the service manager does not answer", code=1)
    if command != "daemon-reload" and not found:
        return refuse(f"no unit was found for {sys.argv[1:]}", code=5)
    CHANGES[command](state)
    state["calls"].append(f"systemctl {command}")
    return 0


def main() -> int:
    command = sys.argv[1]
    names = [
        word.removesuffix(".service")
        for word in sys.argv[2:]
        if not word.startswith("-")
    ]
    with world() as state:
        found = state["unit"]["installed"] and names == [UNIT]
        if command in CHANGES:
            return _change(state, command, found)
        if command in READS:
            return READS[command](state["unit"], found)
    return refuse(f"systemctl knows no {sys.argv[1:]}", code=1)


if __name__ == "__main__":
    sys.exit(main())
