"""Check from outside Wazuh that it still watches.

Usage::

    python3 script.py SETTINGS_JSON MANAGER_JSON

SETTINGS_JSON:
    ``host``, the ``application`` a marker is sent under and the journal
    ``field`` that names it, the ``units`` that have to be active, the ``run_dir``
    with the process files of the agent, the ``wait_file`` it holds while it has
    no manager, the seconds after which a problem has to be there still
    (``settle``), the seconds between two markers (``period``), those a marker
    may take after its period began (``grace``) and whether the manager runs on
    this host (``leads``).

MANAGER_JSON:
    Read on the host of the manager only: the ``pause_file`` of the manager, the
    folder with one file per watched host (``hosts``) and the shell commands
    that list its processes (``processes``) and search its events (``search``,
    reads the query on its input and ends its output with the HTTP code).

Returns:
    Exit code 1 and one line per problem, so systemd raises the alarm.
"""

import json
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

GREETING = "wazuh watches "
FROZEN = "T"
RUNS = " is running..."
PAUSE_SECONDS = 15
COMMAND_SECONDS = 60


def run(argv, given=None):
    """
    Args:
        argv: the command.
        given: its standard input.

    Returns:
        Its output; empty when it could not start or took too long.
    """
    try:
        return subprocess.run(
            argv,
            input=given,
            capture_output=True,
            text=True,
            errors="replace",
            check=False,
            timeout=COMMAND_SECONDS,
        ).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


def send(settings):
    """
    Args:
        settings: the object of SETTINGS_JSON.
    """
    entry = "\n".join(
        (
            f"MESSAGE={GREETING}{settings['host']}",
            f"SYSLOG_IDENTIFIER={settings['application']}",
            f"{settings['field']}={settings['application']}",
            "",
        )
    )
    run(["logger", "--journald"], given=entry)


def process_state(settings, name):
    """
    Args:
        settings: the object of SETTINGS_JSON.
        name: a program of the agent.

    Returns:
        The letter of its state, empty when it does not run.
    """
    for path in Path(settings["run_dir"]).glob(f"{name}-*.pid"):
        try:
            fields = Path("/proc", path.stem.rpartition("-")[2], "stat").read_text()
        except OSError:
            continue
        return fields.rpartition(")")[2].split()[0]
    return ""


def host_problems(settings):
    """
    Args:
        settings: the object of SETTINGS_JSON.

    Returns:
        What is wrong with the clock and the agent of this host.
    """
    problems = []
    clock = run(["timedatectl", "show", "--property=NTPSynchronized", "--value"])
    if clock.strip() != "yes":
        problems.append("the clock is not synchronized, no time in Wazuh is reliable")
    if not settings["units"]:
        return problems
    idle = [
        unit
        for unit in settings["units"]
        if run(["systemctl", "is-active", unit]).strip() != "active"
    ]
    problems += [f"{unit} is not active" for unit in idle]
    if idle:
        return problems
    if not process_state(settings, "wazuh-agentd"):
        problems.append("wazuh-agentd does not run although its unit is active")
    collector = process_state(settings, "wazuh-logcollector")
    if not collector:
        problems.append("wazuh-logcollector does not run although its unit is active")
    if collector == FROZEN and not Path(settings["wait_file"]).exists():
        problems.append("wazuh-logcollector is frozen although the agent is online")
    return problems


def lasting(find, settle):
    """
    Args:
        find: returns a list of problems.
        settle: the seconds after which a problem has to be there still.

    Returns:
        The problems both looks found, so a restart raises no alarm.
    """
    first = find()
    if not first:
        return []
    time.sleep(settle)
    second = find()
    return [problem for problem in first if problem in second]


def process_problems(manager):
    """
    Args:
        manager: the object of MANAGER_JSON.

    Returns:
        What the manager says about its processes that do not run.
    """
    listed = run(["/bin/sh", "-c", manager["processes"]]).splitlines()
    if not any(line.endswith(RUNS) for line in listed):
        return ["the Wazuh manager does not run"]
    return [f"the Wazuh manager: {line}" for line in listed if not line.endswith(RUNS)]


def heard(settings, manager, since):
    """
    Args:
        settings: the object of SETTINGS_JSON.
        manager: the object of MANAGER_JSON.
        since: the beginning of the period.

    Returns:
        The hosts whose marker Wazuh stored since then, ``None`` when its
        indexer does not answer.
    """
    query = {
        "size": 1000,
        "_source": ["message"],
        "sort": [{"@timestamp": "desc"}],
        "query": {
            "bool": {
                "filter": [
                    {"term": {"service.name": settings["application"]}},
                    {"range": {"@timestamp": {"gte": since.isoformat()}}},
                ]
            }
        },
    }
    answer = run(["/bin/sh", "-c", manager["search"]], given=json.dumps(query))
    if not answer.endswith("200"):
        return None
    return {
        hit["_source"]["message"].removeprefix(GREETING)
        for hit in json.loads(answer[:-3])["hits"]["hits"]
    }


def marker_problems(settings, manager):
    """
    Args:
        settings: the object of SETTINGS_JSON.
        manager: the object of MANAGER_JSON.

    Returns:
        The hosts Wazuh has not heard since the period began. A host that
        joined within the period is not expected yet.
    """
    begin = time.time() // settings["period"] * settings["period"]
    watched = {
        path.name
        for path in Path(manager["hosts"]).iterdir()
        if path.stat().st_mtime < begin
    }
    while True:
        found = heard(settings, manager, datetime.fromtimestamp(begin, UTC))
        if found is not None and watched <= found:
            return []
        if time.time() >= begin + settings["grace"]:
            break
        time.sleep(PAUSE_SECONDS)
    if found is None:
        return ["the Wazuh indexer does not answer"]
    return [f"Wazuh hears nothing from {host}" for host in sorted(watched - found)]


def manager_problems(settings, path):
    """
    Args:
        settings: the object of SETTINGS_JSON.
        path: the file MANAGER_JSON.

    Returns:
        What is wrong with the manager, nothing on a host without one and while
        the operator paused it.
    """
    if not settings["leads"]:
        return []
    manager = json.loads(path.read_text(encoding="utf-8"))
    pause = Path(manager["pause_file"])
    if pause.exists() and pause.read_text(encoding="utf-8").strip() == "stopped":
        print("the Wazuh manager is paused, nobody looks for the markers")
        return []
    processes = lasting(lambda: process_problems(manager), settings["settle"])
    return processes + marker_problems(settings, manager)


def main(argv):
    """
    Args:
        argv: ``[program, settings_json_path, manager_json_path]``.

    Returns:
        The exit code.
    """
    settings = json.loads(Path(argv[1]).read_text(encoding="utf-8"))
    send(settings)
    problems = lasting(lambda: host_problems(settings), settings["settle"])
    problems += manager_problems(settings, Path(argv[2]))
    for problem in problems:
        print(problem)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
