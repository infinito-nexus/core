"""Record what the applications of a deploy log, and ask Wazuh what it found.

Usage::

    python3 -m utils.tests.wazuh.record --apps "APP ..." --source DIR \\
        --out FILE NODE...

A line is redacted on its node, the way the agent of the node would send it.
The recording never fails a deploy: what was not raised or not read is written
down with its reason. A deploy with Wazuh fails when Wazuh found nothing of the
application under test.

Environment:
    ``GITHUB_SERVER_URL``, ``GITHUB_REPOSITORY``, ``GITHUB_RUN_ID`` and
    ``WAZUH_JOB_ID`` lead to the job, ``INFINITO_DEPLOY_MODE``,
    ``INFINITO_DISTRO`` and ``variant`` name its row.
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from utils import PROJECT_ROOT
from utils.roles.applications.wazuh.monitoring import WATCHER, read_role
from utils.tests.wazuh import PROBE_ATTACK, PROBE_LOGIN, PROBE_SHELL

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping, Sequence

ACT_SECONDS = 240
COLLECT_SECONDS = 60
FINDING_SECONDS = 300
PAUSE = 10
ANSWER_SECONDS = 900
UNREAD = "it was raised, but no line of the host says so"
NO_LINES = "a host did not hand over its lines"
FOUND_ALONE = {PROBE_ATTACK, PROBE_SHELL}
ROW = {
    "mode": "INFINITO_DEPLOY_MODE",
    "distro": "INFINITO_DISTRO",
    "variant": "variant",
}


def job_url(environment: Mapping[str, str]) -> str:
    """
    Args:
        environment: the environment of a CI job.

    Returns:
        The address of the job, empty outside of CI.
    """
    run = environment.get("GITHUB_RUN_ID")
    if not run:
        return ""
    server, repository = (
        environment[name] for name in ("GITHUB_SERVER_URL", "GITHUB_REPOSITORY")
    )
    job = environment.get("WAZUH_JOB_ID")
    page = f"{server}/{repository}/actions/runs/{run}"
    return f"{page}/job/{job}" if job else page


class Nodes:
    """
    Args:
        names: the containers that are the hosts of the deploy.
        source: the checkout inside each of them.
        run: starts a command.

    Attributes:
        silent: per host and action why its last answer never came.
    """

    def __init__(
        self,
        names: Sequence[str],
        source: str,
        run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    ) -> None:
        self.names = names
        self.source = source
        self.run = run
        self.silent: dict[str, str] = {}

    def ask(self, node: str, action: str, request: Mapping[str, Any]) -> Any:
        """
        Args:
            node: one of ``names``.
            action: what ``utils.tests.wazuh.node`` does there.
            request: its standard input.

        Returns:
            Its answer, ``None`` when it failed.
        """
        asked = f"{node}: {action}"
        try:
            done = self.run(
                [
                    *("docker", "exec", "-i", "-w", self.source, node),
                    *("python3", "-m", "utils.tests.wazuh.node", action),
                ],
                input=json.dumps(request),
                capture_output=True,
                text=True,
                check=False,
                timeout=ANSWER_SECONDS,
            )
        except subprocess.TimeoutExpired:
            self.silent[asked] = f"no answer within {ANSWER_SECONDS} s"
        else:
            if done.returncode == 0:
                self.silent.pop(asked, None)
                return json.loads(done.stdout.splitlines()[-1])
            self.silent[asked] = (done.stderr.strip().splitlines() or [""])[-1]
        print(f"{asked} failed: {self.silent[asked]}", file=sys.stderr)
        return None


def raise_probes(
    nodes: Nodes, tested: Sequence[str]
) -> tuple[float, dict[str, dict[str, str]]]:
    """
    Args:
        nodes: the hosts of the deploy.
        tested: the applications the deploy is about.

    Returns:
        Since when to look, and per application and probe why no host raised
        it, empty for one that was raised.
    """
    started = time.time()
    request = {
        "seconds": ACT_SECONDS,
        "account": f"probe-{secrets.token_hex(6)}",
        "password": secrets.token_urlsafe(18),
        "first": list(tested),
    }
    raised: dict[str, dict[str, str]] = {}
    for node in nodes.names:
        answer = nodes.ask(node, "act", request)
        if answer is None:
            continue
        started = min(started, answer["since"])
        for application, said in answer["raised"].items():
            held = raised.setdefault(application, {})
            for probe, why in said.items():
                held[probe] = "" if held.get(probe) == "" else why
    return started, raised


def collect_lines(
    nodes: Nodes, since: float, raised: Mapping[str, Mapping[str, str]]
) -> dict[str, dict[str, Any]]:
    """
    Args:
        nodes: the hosts of the deploy.
        since: when the first probe was raised.
        raised: what :func:`raise_probes` returned.

    Returns:
        Per application and probe its ``line``, why it is ``unread`` although
        it was raised, or why it is ``missing``.
    """
    wanted = {(app, probe) for app, said in raised.items() for probe in said}
    hoped = {
        (app, probe)
        for app, probe in wanted
        if raised[app][probe] and probe == PROBE_LOGIN
    }
    wanted = {(app, probe) for app, probe in wanted if not raised[app][probe]}
    found: dict[tuple[str, str], Any] = {}
    unread = {"unread": UNREAD}
    for node in nodes.names:
        answer = nodes.ask(
            node,
            "collect",
            {
                "seconds": COLLECT_SECONDS,
                "since": since,
                "wanted": by_application(wanted - found.keys()),
                "hoped": by_application(hoped - found.keys()),
            },
        )
        if answer is None:
            unread = {"missing": NO_LINES}
        for app, lines in (answer or {}).items():
            found |= {(app, probe): line for probe, line in lines.items()}
        if wanted <= found.keys() >= hoped:
            break
    recorded: dict[str, dict[str, Any]] = {}
    for app, said in raised.items():
        for probe, why in said.items():
            line = found.get((app, probe))
            silent = {"missing": why} if why else unread
            recorded.setdefault(app, {})[probe] = {"line": line} if line else silent
    return recorded


def by_application(pairs: Iterable[tuple[str, str]]) -> dict[str, list[str]]:
    grouped: dict[str, list[str]] = {}
    for app, probe in sorted(pairs):
        grouped.setdefault(app, []).append(probe)
    return grouped


def expected_apps(
    tested: Iterable[str], raised: Mapping[str, Mapping[str, str]], roles_dir: Path
) -> list[str]:
    """
    Args:
        tested: the applications the deploy is about.
        raised: what :func:`raise_probes` returned.
        roles_dir: the ``roles/`` directory of a checkout.

    Returns:
        The applications Wazuh has to find something of: the tested ones an
        attack request or a shell is possible for, and every one beside it that
        got one when only Wazuh itself is tested.
    """
    own = [
        app
        for app in tested
        if app != WATCHER and FOUND_ALONE & set(read_role(roles_dir / app).probes)
    ]
    beside = [
        app
        for app, said in raised.items()
        if any(said.get(probe) == "" for probe in FOUND_ALONE)
    ]
    return own or sorted(beside)


def ask_wazuh(
    nodes: Nodes,
    since: float,
    apps: Sequence[str],
    others: Iterable[str],
    *,
    watched: bool,
) -> dict[str, str] | None:
    """
    Args:
        nodes: the hosts of the deploy.
        since: when the first probe was raised.
        apps: the applications Wazuh has to find something of.
        others: further ones it is asked about without waiting for them.
        watched: whether the deploy names Wazuh.

    Returns:
        Per application the title of a finding, ``None`` without Wazuh.
    """
    request = {"since": since, "applications": sorted({*apps, *others})}
    found: dict[str, str] = {}
    due = time.monotonic() + FINDING_SECONDS
    while True:
        answers = [nodes.ask(node, "findings", request) for node in nodes.names]
        if not watched and all(answer is None for answer in answers):
            return None
        for answer in answers:
            found |= answer or {}
        if found.keys() >= set(apps) or time.monotonic() > due:
            return found
        time.sleep(PAUSE)


def parse_args(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="record")
    parser.add_argument("--apps", required=True)
    parser.add_argument("--source", required=True)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("nodes", nargs="+")
    return parser.parse_args(argv)


def main(argv: Sequence[str]) -> int:
    """
    Args:
        argv: the arguments.

    Returns:
        1 when Wazuh is deployed and found nothing of a tested application.
    """
    args = parse_args(argv)
    tested = args.apps.replace(",", " ").split()
    nodes = Nodes(args.nodes, args.source)
    since, raised = raise_probes(nodes, tested)
    recorded = collect_lines(nodes, since, raised)
    apps = expected_apps(tested, raised, PROJECT_ROOT / "roles")
    found = ask_wazuh(nodes, since, apps, raised, watched=WATCHER in tested)
    lost = [] if found is None else [app for app in apps if app not in found]
    passed = found is None or bool(apps and not lost)
    result = {
        "job": job_url(os.environ),
        "date": datetime.now(UTC).date().isoformat(),
        "row": {key: os.environ.get(name, "") for key, name in ROW.items()},
        "tested": tested,
        "apps": recorded,
        "silent": nodes.silent,
        "findings": found,
        "passed": passed,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2, sort_keys=True), encoding="utf-8")
    for app, probes in recorded.items():
        for probe, said in probes.items():
            state = next(iter(said))
            why = "" if state == "line" else f": {said[state]}"
            print(f"recorded: {app}: {probe}: {state}{why}")
    if found is None:
        print("Wazuh is not part of this deploy: its findings are not proven here")
        return 0
    for app, title in sorted(found.items()):
        print(f"Wazuh found: {app}: {title}")
    if not passed:
        print(f"Wazuh found nothing of {', '.join(lost) or 'any application'}")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
