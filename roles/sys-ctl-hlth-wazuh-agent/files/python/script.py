#!/usr/bin/env python3
import argparse
import glob
import os
import re
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

ACTIVE_AGENT_STATES = ("Active", "Active/Local")
AGENT_LINE = re.compile(r"^\s*ID: (\d+), Name: (.+?), IP: .*, (\S.*?)\s*$")
KEEPALIVE_LINE = re.compile(r"^\s*Last keep alive:\s+(\d+)\s*$", re.MULTILINE)
STATE_LINE = re.compile(r"^(\w+)='(.*)'$")
STATE_REPORT_KEYS = ("status", "msg_buffer")


def parse_state(text):
    """
    Args:
        text: the state file's content.

    Returns:
        The key='value' pairs of wazuh-agentd.state.
    """
    return {
        match.group(1): match.group(2)
        for match in (STATE_LINE.match(line.strip()) for line in text.splitlines())
        if match
    }


def ack_age(state, now):
    """
    Args:
        state: parsed wazuh-agentd.state.
        now: the current local time.

    Returns:
        Seconds since the last manager ACK, None when the state holds no parsable one.
    """
    if "last_ack" not in state:
        return None
    try:
        acked = datetime.strptime(state["last_ack"], "%Y-%m-%d %H:%M:%S").astimezone()
    except ValueError:
        return None
    return int((now - acked).total_seconds())


def evaluate_host(service_active, agentd_age, state, now, threshold):
    """
    Args:
        service_active: whether the agent's systemd unit is active.
        agentd_age: seconds since wazuh-agentd started, None when it is not running.
        state: parsed wazuh-agentd.state, None when the file is missing.
        now: the current local time.
        threshold: seconds a disconnect is tolerated, and the grace after wazuh-agentd starts.

    Returns:
        The host agent's problems, empty when it is healthy.
    """
    if not service_active:
        return ["the agent service is not active"]
    if agentd_age is None:
        return ["the agent service is active, but wazuh-agentd is not running"]
    if agentd_age < threshold:
        return []
    if state is None:
        return ["wazuh-agentd has written no state file"]
    if state.get("status") == "connected":
        return []
    return disconnect_problems(state, now, threshold)


def disconnect_problems(state, now, threshold):
    """
    Args:
        state: parsed wazuh-agentd.state of an agent that is not connected.
        now: the current local time.
        threshold: seconds a disconnect is tolerated.

    Returns:
        The disconnect problem, empty while the last manager ACK is within the threshold.
    """
    missing = [key for key in STATE_REPORT_KEYS if key not in state]
    if missing:
        return [f"wazuh-agentd.state lacks {', '.join(missing)}"]
    age = ack_age(state, now)
    if age is not None and age < threshold:
        return []
    ack = "never" if age is None else f"{age} s ago"
    return [
        (
            f"wazuh-agentd is {state['status']}: last manager ACK {ack} "
            f"(threshold {threshold} s), {state['msg_buffer']} events buffered"
        )
    ]


def evaluate_manager(listing, keepalives, since_change, now_epoch, threshold):
    """
    Args:
        listing: output of agent_control -l, None when the manager is unreachable.
        keepalives: agent id to its last keepalive epoch from agent_control -i, None for never.
        since_change: seconds since the manager container last started or stopped, None when unknown.
        now_epoch: the current time in epoch seconds.
        threshold: seconds a disconnect is tolerated, and the grace after the manager starts or stops.

    Returns:
        The manager's problems with its registered agents, empty when all are Active.
    """
    if since_change is not None and since_change < threshold:
        return []
    if listing is None:
        return ["the Wazuh manager is unreachable"]
    problems = []
    for agent_id, name, status in parse_agents(listing):
        if agent_id == "000" or status in ACTIVE_AGENT_STATES:
            continue
        keepalive = keepalives.get(agent_id)
        if keepalive is not None and now_epoch - keepalive < threshold:
            continue
        seen = "never" if keepalive is None else f"{int(now_epoch - keepalive)} s ago"
        problems.append(
            f"agent {agent_id} ({name}) is {status}: last keepalive {seen} (threshold {threshold} s)"
        )
    return problems


def evaluate_clock(ntp_synchronized):
    """
    Args:
        ntp_synchronized: timedatectl's NTPSynchronized value, None when it could not be read.

    Returns:
        The clock problem, empty when the host clock is synchronized.
    """
    if ntp_synchronized is None:
        return [
            "the host clock synchronization could not be read (timedatectl NTPSynchronized); Wazuh event times cannot be trusted"
        ]
    if ntp_synchronized == "yes":
        return []
    return [
        f"the host clock is not synchronized (NTPSynchronized={ntp_synchronized}); Wazuh event times cannot be trusted"
    ]


def evaluate_collector(collector_state, agent_locked):
    """
    Args:
        collector_state: wazuh-logcollector's process state letter, None when it is not running.
        agent_locked: whether wazuh-agentd's offline lock (queue/sockets/.wait) exists.

    Returns:
        The collector problem, empty unless it is frozen while the agent is online.
    """
    if collector_state == "T" and not agent_locked:
        return [
            "wazuh-logcollector is frozen although the agent is online; no log line is collected until it is resumed"
        ]
    return []


def daemon_pids(run_dir, name):
    """
    Args:
        run_dir: the agent's var/run directory.
        name: the daemon whose <name>-<pid>.pid files to read.

    Returns:
        The pids the daemon's PID files name.
    """
    return [
        pid_file.rsplit("-", 1)[1].split(".", 1)[0]
        for pid_file in glob.glob(str(Path(run_dir) / f"{name}-*.pid"))
    ]


def proc_stat(pid):
    """
    Args:
        pid: the process id.

    Returns:
        The fields of /proc/<pid>/stat after the command name, starting with the state letter.
    """
    return (
        Path(f"/proc/{pid}/stat").read_text(encoding="ascii").rsplit(")", 1)[1].split()
    )


def collector_state(run_dir):
    for pid in daemon_pids(run_dir, "wazuh-logcollector"):
        try:
            return proc_stat(pid)[0]
        except (OSError, IndexError):
            continue
    return None


def parse_agents(listing):
    """
    Args:
        listing: output of agent_control -l.

    Returns:
        (id, name, status) of every agent line.
    """
    return [
        match.groups() for match in map(AGENT_LINE.match, listing.splitlines()) if match
    ]


def process_age(pid):
    start_ticks = int(proc_stat(pid)[19])
    uptime = float(Path("/proc/uptime").read_text(encoding="ascii").split()[0])
    return uptime - start_ticks / os.sysconf("SC_CLK_TCK")


def agentd_age(run_dir):
    for pid in daemon_pids(run_dir, "wazuh-agentd"):
        try:
            return process_age(pid)
        except (OSError, ValueError, IndexError):
            continue
    return None


def run(argv):
    result = subprocess.run(argv, capture_output=True, text=True, check=False)
    return result.stdout if result.returncode == 0 else None


def epoch(timestamp):
    return (
        datetime.fromisoformat(timestamp.strip()[:26].rstrip("Z"))
        .replace(tzinfo=UTC)
        .timestamp()
    )


def manager_container(name, stack, resolver):
    """
    Args:
        name: the manager's compose container name, or its swarm service key when stack is set.
        stack: the manager's swarm stack, empty in compose mode.
        resolver: the resolve-container-id helper that maps stack and service key to the running task's container.

    Returns:
        The manager container to inspect and exec into, None when it cannot be resolved.
    """
    if not stack:
        return name
    resolved = run([resolver, stack, name])
    return resolved.strip() if resolved else None


def manager_problems(container, threshold):
    if container is None:
        return evaluate_manager(None, {}, None, time.time(), threshold)
    inspect = run(
        [
            "container",
            "inspect",
            "-f",
            "{{.State.Running}} {{.State.StartedAt}} {{.State.FinishedAt}}",
            container,
        ]
    )
    since_change = None
    if inspect:
        running, started, finished = inspect.split()
        since_change = time.time() - epoch(started if running == "true" else finished)
    listing = run(
        ["container", "exec", container, "/var/ossec/bin/agent_control", "-l"]
    )
    keepalives = {}
    for agent_id, _name, status in parse_agents(listing or ""):
        if agent_id == "000" or status in ACTIVE_AGENT_STATES:
            continue
        detail = (
            run(
                [
                    "container",
                    "exec",
                    container,
                    "/var/ossec/bin/agent_control",
                    "-i",
                    agent_id,
                ]
            )
            or ""
        )
        match = KEEPALIVE_LINE.search(detail)
        keepalives[agent_id] = int(match.group(1)) if match else None
    return evaluate_manager(listing, keepalives, since_change, time.time(), threshold)


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Check the Wazuh agent and the host clock on this host and, on the manager host, every registered agent."
    )
    parser.add_argument("--service", required=True, help="systemd unit of the agent")
    parser.add_argument(
        "--run-dir", required=True, help="the agent's var/run directory"
    )
    parser.add_argument(
        "--threshold",
        required=True,
        type=int,
        help="seconds of tolerated disconnect and of grace after a start",
    )
    parser.add_argument(
        "--manager",
        help="manager container name, or its service key with --manager-stack; checks every registered agent when set",
    )
    parser.add_argument(
        "--manager-stack",
        default="",
        help="swarm stack of the manager; its running task's container is resolved on every run",
    )
    parser.add_argument(
        "--resolver",
        default="",
        help="resolve-container-id helper used with --manager-stack",
    )
    parser.add_argument(
        "--wait-file",
        required=True,
        help="wazuh-agentd's offline lock file (WAZUH_AGENT_WAIT_FILE)",
    )
    parser.add_argument(
        "--collector-grace",
        required=True,
        type=int,
        help="seconds a frozen collector may lag behind the lock (HLTH_WAZUH_AGENT_COLLECTOR_GRACE)",
    )
    return parser.parse_args(argv)


def main():
    args = parse_args()

    try:
        state = parse_state(
            (Path(args.run_dir) / "wazuh-agentd.state").read_text(encoding="utf-8")
        )
    except FileNotFoundError:
        state = None
    service_active = (
        subprocess.run(
            ["systemctl", "is-active", "--quiet", args.service], check=False
        ).returncode
        == 0
    )
    problems = evaluate_host(
        service_active,
        agentd_age(args.run_dir),
        state,
        datetime.now().astimezone(),
        args.threshold,
    )
    ntp = run(["timedatectl", "show", "--property=NTPSynchronized", "--value"])
    problems += evaluate_clock(ntp.strip() if ntp is not None else None)
    if evaluate_collector(collector_state(args.run_dir), Path(args.wait_file).exists()):
        time.sleep(args.collector_grace)
        problems += evaluate_collector(
            collector_state(args.run_dir), Path(args.wait_file).exists()
        )
    if args.manager:
        problems += manager_problems(
            manager_container(args.manager, args.manager_stack, args.resolver),
            args.threshold,
        )

    for problem in problems:
        print(f"❌ {problem}")
    if problems:
        sys.exit(1)
    print(f"✅ No Wazuh agent problem beyond the {args.threshold} s threshold")


if __name__ == "__main__":
    main()
