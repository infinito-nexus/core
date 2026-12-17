"""
Inputs:
    ``--config``: the JSON settings file the role renders.

Outputs:
    ``key_state.json`` in the settings' ``state_dir``, written atomically; one
    journal line and one alarm per change between alive and dead, by label
    only.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from quota_plan import litellm_key_plan

STATE_FILE = "key_state.json"
PROBE_SOURCE = Path(__file__).with_name("probe.py")
ALIVE = "alive"
DEAD = "dead"
UNSEEN = {"alive": True, "probed": 0}


def planned_orders(settings, today):
    """
    Args:
        settings: the watcher settings the role renders.
        today: ISO date the plan is computed for.

    Returns:
        ``{key_env: order}`` for every key today's plan keeps; ``order`` is
        None for a provider without quota entries. A key absent from the
        result is expired.
    """
    plan = litellm_key_plan(
        settings["quotas"],
        settings["key_counts"],
        today,
        settings["rates"],
        settings["chain"],
    )
    env_of = {(key["provider"], key["index"]): key["env"] for key in settings["keys"]}
    return {
        env_of[(provider, entry["index"])]: entry.get("order")
        for provider, entries in plan.items()
        for entry in entries
        if (provider, entry["index"]) in env_of
    }


def due_keys(settings, previous, orders, now):
    """
    Args:
        settings: the watcher settings the role renders.
        previous: ``{key_env: entry}`` of the last run.
        orders: the keys today's plan keeps, as ``planned_orders`` returns.
        now: the current epoch seconds.

    Returns:
        The keys to probe this run: every planned key last seen alive or never
        seen, and every dead one whose last probe is ``dead_probe_interval``
        seconds old.
    """
    due = []
    interval = float(settings["dead_probe_interval"])
    for key in settings["keys"]:
        if key["env"] not in orders:
            continue
        last = {**UNSEEN, **(previous.get(key["env"]) or {})}
        if last["alive"] or now - float(last["probed"]) >= interval:
            due.append(key)
    return due


def merge(settings, previous, verdicts, orders, now):
    """
    Args:
        settings: the watcher settings the role renders.
        previous: ``{key_env: entry}`` of the last run.
        verdicts: ``{key_env: alive|dead|unknown}`` of this run's probes.
        orders: the keys today's plan keeps, as ``planned_orders`` returns.
        now: the current epoch seconds.

    Returns:
        ``(keys, changes)``: the new ``{key_env: entry}`` and the
        ``(label, provider, alive)`` of every key whose liveness flipped. An
        ``unknown`` verdict keeps the previous liveness; a key never seen
        counts as alive before its first probe.
    """
    keys = {}
    changes = []
    for key in settings["keys"]:
        env = key["env"]
        last = {**UNSEEN, **(previous.get(env) or {})}
        was_alive = bool(last["alive"])
        verdict = verdicts.get(env)
        alive = was_alive if verdict not in (ALIVE, DEAD) else verdict == ALIVE
        last_probed = last["probed"]
        planned = env in orders
        keys[env] = {
            "provider": key["provider"],
            "label": key["label"],
            "alive": alive,
            "planned": planned,
            "routable": alive and planned,
            "order": orders.get(env),
            "probed": now if env in verdicts else last_probed,
        }
        if alive != was_alive:
            changes.append((key["label"], key["provider"], alive))
    return keys, changes


def notice(label, provider, alive):
    """
    Args:
        label: the key's label.
        provider: the key's provider.
        alive: the key's new liveness.

    Returns:
        The one-line message reported for the change.
    """
    state = "back in routing" if alive else "dead and out of routing"
    return f"LiteLLM {provider} key '{label}' is {state}"


def run_probe(settings, keys, run):
    """
    Args:
        settings: the watcher settings the role renders.
        keys: the keys to probe.
        run: ``subprocess.run`` or a stand-in.

    Returns:
        ``{key_env: verdict}``; empty when the container could not be asked,
        which leaves every key as it was.
    """
    if not keys:
        return {}
    timeout = int(settings["timeout"])
    request = {
        "timeout": timeout,
        "probes": settings["probes"],
        "keys": [{"env": key["env"], "provider": key["provider"]} for key in keys],
    }
    result = run(
        [
            "container",
            "exec",
            "-i",
            settings["container"],
            "python3",
            "-c",
            PROBE_SOURCE.read_text(encoding="utf-8"),
        ],
        input=json.dumps(request),
        capture_output=True,
        text=True,
        timeout=timeout * 2 + 30,
        check=False,
    )
    if result.returncode != 0:
        print(
            f"key probe could not run in {settings['container']} "
            f"(exit {result.returncode}); keeping the last state",
            flush=True,
        )
        return {}
    try:
        verdicts = json.loads(result.stdout)
    except ValueError:
        print("key probe answered no JSON; keeping the last state", flush=True)
        return {}
    return verdicts if isinstance(verdicts, dict) else {}


def raise_alarm(settings, message, run):
    """
    Args:
        settings: the watcher settings the role renders.
        message: the change to report.
        run: ``subprocess.run`` or a stand-in.
    """
    escaped = run(
        ["systemd-escape", message], capture_output=True, text=True, check=False
    )
    if escaped.returncode != 0:
        print("alarm not sent: systemd-escape failed", flush=True)
        return
    unit = f"{settings['alarm_unit_prefix']}{escaped.stdout.strip()}.service"
    started = run(
        ["systemctl", "start", "--no-block", unit],
        capture_output=True,
        text=True,
        check=False,
    )
    if started.returncode != 0:
        print("alarm not sent: the alarm composer did not start", flush=True)


def load_previous(state_dir):
    """
    Args:
        state_dir: the directory holding the state file.

    Returns:
        ``{key_env: entry}`` of the last run, or ``{}`` without a readable one.
    """
    try:
        state = json.loads((Path(state_dir) / STATE_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    keys = state.get("keys") if isinstance(state, dict) else None
    return keys if isinstance(keys, dict) else {}


def write_state(state_dir, keys, stale_after, now):
    """
    Args:
        state_dir: the directory the container mounts.
        keys: ``{key_env: entry}`` as ``merge`` returns it.
        stale_after: seconds after which a reader ignores this state.
        now: the current epoch seconds.
    """
    directory = Path(state_dir)
    directory.mkdir(parents=True, exist_ok=True)
    payload = {"generated": now, "stale_after": stale_after, "keys": keys}
    handle, temporary = tempfile.mkstemp(dir=directory, prefix=".key_state.")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            json.dump(payload, stream, sort_keys=True)
        Path(temporary).chmod(0o644)
        Path(temporary).replace(directory / STATE_FILE)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def watch(settings, now, today, run):
    """
    Args:
        settings: the watcher settings the role renders.
        now: the current epoch seconds.
        today: ISO date the ranking is computed for.
        run: ``subprocess.run`` or a stand-in.

    Returns:
        The messages of the changes this run reported.
    """
    previous = load_previous(settings["state_dir"])
    orders = planned_orders(settings, today)
    verdicts = run_probe(settings, due_keys(settings, previous, orders, now), run)
    keys, changes = merge(settings, previous, verdicts, orders, now)
    write_state(settings["state_dir"], keys, float(settings["stale_after"]), now)
    messages = [notice(*change) for change in changes]
    for message in messages:
        print(message, flush=True)
        raise_alarm(settings, message, run)
    return messages


def main(argv=None):
    """
    Args:
        argv: command line arguments; ``--config`` names the settings file.

    Returns:
        The process exit status.
    """
    parser = argparse.ArgumentParser(
        description="Watch the gateway's provider keys and publish which of them may route."
    )
    parser.add_argument("--config", required=True)
    args = parser.parse_args(argv)
    settings = json.loads(Path(args.config).read_text(encoding="utf-8"))
    now = time.time()
    watch(settings, now, time.strftime("%Y-%m-%d", time.gmtime(now)), subprocess.run)
    return 0


if __name__ == "__main__":
    sys.exit(main())
