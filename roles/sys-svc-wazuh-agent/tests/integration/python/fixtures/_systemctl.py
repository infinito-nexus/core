#!/usr/bin/env python3
"""
Args:
    FAKE_WORLD: see ``_world.py``.
    FAKE_HOME: Directory of the agent.
    FAKE_UNITS: Directory of the units a role writes.
"""

import os
import re
import sys
from pathlib import Path

from _world import refuse, world

AGENT = "wazuh-agent.service"
NEW = {"active": False, "enabled": False}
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


CHANGES = {
    "start": {"active": True},
    "restart": {"active": True},
    "stop": {"active": False},
    "enable": {"enabled": True},
    "disable": {"enabled": False},
}


def _exists(state, name):
    if name == AGENT:
        return state["unit"]["installed"]
    return "@" in name or (Path(os.environ["FAKE_UNITS"]) / name).exists()


def _held(state, name):
    return state["unit"] if name == AGENT else state["units"].setdefault(name, {**NEW})


def _show(state, name):
    print(f"LoadState={'loaded' if _exists(state, name) else 'not-found'}")
    print(f"ActiveState={'active' if _held(state, name)['active'] else 'inactive'}")
    folder = Path(os.environ["FAKE_UNITS"]) / f"{name}.d"
    for dropin in sorted(folder.glob("*.conf")):
        with dropin.open(encoding="utf-8") as lines:
            print("".join(line for line in lines if line.startswith("LogExtraFields=")))
    return 0


def _is_enabled(state, name):
    enabled = _held(state, name)["enabled"]
    print("enabled" if enabled else "disabled")
    return 0 if enabled else 1


READS = {"show": _show, "is-enabled": _is_enabled}


def _change(state, command, name):
    if state["unit"]["broken"]:
        return refuse("the service manager does not answer", code=1)
    if command == "daemon-reload":
        state["calls"].append(f"systemctl {command}")
        return 0
    if not _exists(state, name):
        return refuse(f"no unit was found for {sys.argv[1:]}", code=5)
    if name == AGENT and command == "start":
        _start(state)
    else:
        _held(state, name).update(CHANGES[command])
    words = [command] if name == AGENT else [command, name]
    state["calls"].append(" ".join(["systemctl", *words]))
    return 0


def main() -> int:
    command, *words = [word for word in sys.argv[1:] if not word.startswith("-")]
    names = [
        word if word.endswith((".service", ".socket", ".timer")) else f"{word}.service"
        for word in words
    ]
    with world() as state:
        if command == "list-unit-files":
            for name in names:
                if _exists(state, name):
                    print(f"{name} enabled")
            return 0
        name = names[0] if names else ""
        if command in CHANGES or command == "daemon-reload":
            return _change(state, command, name)
        if command in READS:
            return READS[command](state, name)
    return refuse(f"systemctl knows no {sys.argv[1:]}", code=1)


if __name__ == "__main__":
    sys.exit(main())
