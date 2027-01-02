"""Deploy a central engine and one app onto the k3s lab, then try one part of what
the engine promises for its data.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.db.faults.__main__ import ENGINES
from utils.roles.entity.name import entity_name
from utils.roles.mapping import ROLE_FILE_META_SERVICES
from utils.tests.kubernetes.matrix import BACKUP_APP
from utils.tests.swarm.run import run_step

if TYPE_CHECKING:
    from collections.abc import Mapping

TOOLS = PROJECT_ROOT / "scripts/tests/deploy/kubernetes/data"
KUBECTL = str(TOOLS / "kubectl.sh")
RESTORE = "restore"
RESTORED = ("svc-db-mariadb",)
SERVERS = "servers"
BEHIND = "--behind"
APPS = {
    "svc-db-mariadb": "web-app-yourls",
    "svc-db-openldap": "web-app-jenkins",
    "svc-db-postgres": "web-app-chess",
    "svc-db-redis": "web-app-openwebui",
}
ROUNDS: dict[str, tuple[tuple[str, ...], ...]] = {
    SERVERS: (("dead", "hangs", "cut", "two"),),
    "instances": (
        ("move", "change", "pod", "proxy", "all", "volume", "copies", "loss"),
        ("volume", "--hits=replica"),
        ("pod", BEHIND),
    ),
}
AFTERWARDS = ("pod",)
NODE_FAULT = ("python3", "-m", "utils.tests.kubernetes.node_fault")
SECONDS_TO_REPLACE = 900
SECONDS_TO_ROLL = 600
SECONDS_TO_FORGET = 300
SECONDS_BETWEEN = 15
FORGET = "forget it"
CLOUDNATIVEPG = "svc-db-postgres"
CLOUDNATIVEPG_KIND = "clusters.postgresql.cnpg.io"
OWNERS = ("Cluster", "StatefulSet")


def rounds(
    app_id: str, results: Path, env: Mapping[str, str], given: tuple[str, ...]
) -> list[str]:
    """
    Args:
        app_id: the role of the engine.
        results: the folder for the rounds and their records.
        env: the environment of the lab.
        given: the faults, then further options of ``utils.roles.db.faults``.

    Returns:
        The call of the fault test.
    """
    faults = [word for word in given if not word.startswith("--")]
    engine = entity_name(app_id)
    program = "roll_cloudnativepg.sh" if app_id == CLOUDNATIVEPG else "roll.sh"
    roll = (TOOLS / program, KUBECTL, app_id, engine, SECONDS_TO_ROLL)
    return [
        "python3",
        "-m",
        "utils.roles.db.faults",
        f"--engine={engine}",
        f"--application={APPS[app_id]}",
        f"--results={results / 'rounds.jsonl'}",
        f"--records={results / 'records'}",
        f"--kubectl={KUBECTL}",
        f"--fault-command={' '.join(NODE_FAULT)}",
        f"--change-command={' '.join(map(str, roll))}",
        *(f"--access={name}={name}" for name in env["SWARM_LAB_MANAGERS"].split()),
        *(f"--fault={fault}" for fault in faults),
        *(word for word in given if word not in faults),
    ]


def lost_server(app_id: str, env: Mapping[str, str]) -> str:
    """
    Args:
        app_id: the role of the engine.
        env: the environment of the lab.

    Returns:
        A server that holds an instance and does not answer for the lab.
    """
    asked = [KUBECTL, "get", "pods", f"--namespace={app_id}", "--output=json"]
    done = subprocess.run(asked, capture_output=True, text=True, check=True)
    found = {
        pod["spec"]["nodeName"]
        for pod in json.loads(done.stdout)["items"]
        if pod["metadata"]["ownerReferences"][0]["kind"] in OWNERS
    }
    return min(found - {env["SWARM_LAB_MANAGERS"].split()[0]})


def steps(
    part: str, app_id: str, results: Path, env: Mapping[str, str]
) -> list[tuple[str, list[str]]]:
    """
    Args:
        part: a key of ``ROUNDS``.
        app_id: the role of the engine.
        results: the folder for the rounds and their records.
        env: the environment of the lab.

    Returns:
        Label and call of every step after the deploy.
    """
    return [
        (f"faults: {' '.join(given)}", rounds(app_id, results, env, given))
        for given in ROUNDS[part]
        if BEHIND not in given or ENGINES[entity_name(app_id)].behind.is_file()
    ]


def whole(app_id: str) -> list[str]:
    """
    Args:
        app_id: the role of the engine.

    Returns:
        The call that waits until the engine has all its instances.
    """
    name = entity_name(app_id)
    if app_id != CLOUDNATIVEPG:
        return [KUBECTL, "rollout", "status", f"statefulset/{name}"]
    meta = load_yaml_any(str(PROJECT_ROOT / "roles" / app_id / ROLE_FILE_META_SERVICES))
    wanted = meta[name]["cluster"]["instances"]
    return [
        *(KUBECTL, "wait", f"{CLOUDNATIVEPG_KIND}/{name}"),
        f"--for=jsonpath={{.status.readyInstances}}={wanted}",
    ]


def forget(call: list[str], env: Mapping[str, str]) -> int:
    """
    Args:
        call: the tool that takes the lost server out of the cluster.
        env: the environment of the lab.

    Returns:
        Its last exit status. It refuses while the engine has no writer on another
        server, so it is asked again until the writer had time to move.
    """
    end = time.monotonic() + SECONDS_TO_FORGET
    while rc := run_step(call, env=dict(env), label=FORGET):
        if time.monotonic() >= end:
            break
        time.sleep(SECONDS_BETWEEN)
    return rc


def replace(app_id: str, results: Path, env: Mapping[str, str]) -> int:
    """
    Args:
        app_id: the role of the engine.
        results: the folder for the rounds and their records.
        env: the environment of the lab.

    Returns:
        Zero when the engine has all its instances again after a server is gone
        for good, and its new writer loses nothing.
    """
    server = lost_server(app_id, env)
    waited = f"--timeout={SECONDS_TO_REPLACE}s"
    here = f"--namespace={app_id}"
    calls = {
        f"lose {server} for good": [*NODE_FAULT, "kill", server],
        "wait until the cluster misses it": [
            *(KUBECTL, "wait", "node", server, waited),
            "--for=condition=Ready=Unknown",
        ],
        FORGET: [
            *("make", "k3s-forget-server", f"host={server}"),
            f"args=--kubectl {KUBECTL}",
        ],
        "wait for its instance on another server": [
            *(*whole(app_id), here, waited),
        ],
        "compare the instances after one more move": rounds(
            app_id, results, env, AFTERWARDS
        ),
    }
    for label, call in calls.items():
        rc = (
            forget(call, env)
            if label == FORGET
            else run_step(call, env=dict(env), label=label)
        )
        if rc:
            return rc
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="utils.tests.kubernetes.data", description=__doc__
    )
    parser.add_argument("--part", required=True, choices=(*ROUNDS, RESTORE))
    parser.add_argument("--results", required=True, type=Path)
    args = parser.parse_args(argv)
    env = os.environ.copy()
    app_id = env["APP_ID"]
    env["SWARM_LAB_CONSUMER"] = APPS[app_id]
    if args.part == RESTORE:
        if app_id not in RESTORED:
            parser.error(f"the lab has no steps to restore {app_id} yet")
        env["APP_ID"] = BACKUP_APP
    rc = run_step(
        ["python3", "-m", "utils.tests.kubernetes.matrix"], env=env, label="deploy"
    )
    if rc or args.part == RESTORE:
        return rc
    codes = [
        run_step(call, env=env, label=label)
        for label, call in steps(args.part, app_id, args.results, env)
    ]
    if not any(codes) and args.part == SERVERS:
        codes.append(replace(app_id, args.results, env))
    return int(any(codes))


if __name__ == "__main__":
    sys.exit(main())
