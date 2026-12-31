#!/usr/bin/env python3
"""Do ``docker exec``, ``inspect``, ``logs``, ``restart`` and ``service update --force`` on pods.

The container wrapper hands over every such call whose target is
``<role>/<service>``, or ``<service>.<role>.svc``, the name of the Service in
front of the pods. No container of a role is named like either. Only ``exec`` also
reaches the pods an operator runs behind such a Service, because nobody but the
operator restarts them.

A service that runs once per server is a DaemonSet. A command for it runs in the
pod of every server, one after the other, and the first that fails ends it: a
reload that reached one server only would leave the others on the old files.

A service that runs once and ends is a Job. Its log and its state can be read, but
no container stays in which a command could run, or which could start anew.

Kubernetes puts the command line of an exec into the address of a request, where
the audit log of the cluster keeps it, and it knows neither variables nor another
user. ``-e``, ``-u`` and ``-w`` are therefore done by a shell in the container,
whose program is the ``.sh`` file beside this one. It reads the variables from the
first lines of its input, so that no value shows up in a process list or a log.

Args:
    argv: the subcommand and its arguments, as ``docker`` takes them.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from itertools import dropwhile
from pathlib import Path
from typing import TYPE_CHECKING, NoReturn

from container_kubernetes_input import feed, input_of

if TYPE_CHECKING:
    from container_kubernetes_input import Input

EXEC_VALUES = {
    "-e": "env",
    "--env": "env",
    "-u": "user",
    "--user": "user",
    "-w": "folder",
    "--workdir": "folder",
}
EXEC_SWITCHES = {
    "-i": "-i",
    "--interactive": "-i",
    "-t": "-t",
    "--tty": "-t",
    "-it": "-it",
    "-ti": "-it",
}
STATES = {
    "Health.Status": ("starting", "healthy"),
    "Restarting": ("true", "false"),
    "Running": ("false", "true"),
    "Status": ("restarting", "running"),
}
FIELD = re.compile(r"\{\{\s*\.State\.([A-Za-z.]+)\s*\}\}")
NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
UNIX_TIME = re.compile(r"[0-9]+(\.[0-9]+)?")
RESTART_LIMIT = "10m"
KINDS = ("deployment", "daemonset")
SERVICE_LABEL = "app.kubernetes.io/name"
INSTEAD = {
    "kill": "exec",
    "rm": "restart",
    "start": "restart",
    "stop": "restart",
}


def die(message: str, code: int = 2) -> NoReturn:
    print(f"[container] {message}", file=sys.stderr)
    raise SystemExit(code)


def run(call: list[str]) -> None:
    """End this program with the exit code of *call* unless that is 0.

    Args:
        call: the command, which gets the input of this program.
    """
    code = subprocess.run(call, check=False).returncode
    if code:
        raise SystemExit(code if code > 0 else 128 - code)


def split(
    argv: list[str],
    values: dict[str, str],
    switches: dict[str, str] | None = None,
    mixed: bool = False,
) -> tuple[list[tuple[str, str]], list[str]]:
    """
    Args:
        argv: the arguments of a subcommand.
        values: the options that carry a value, each with the name to report.
        switches: the options that carry none, each with the name to report.
        mixed: whether options may follow the target.

    Returns:
        The options found, each with its value, and everything else.
    """
    found: list[tuple[str, str]] = []
    plain: list[str] = []
    rest = list(argv)
    while rest and (mixed or rest[0].startswith("-")):
        item = rest.pop(0)
        option, joined, value = item.partition("=")
        if not item.startswith("-"):
            plain.append(item)
        elif switches and option in switches and not joined:
            found.append((switches[option], ""))
        elif option in values:
            if not joined and not rest:
                die(f"{option} carries no value")
            found.append((values[option], value if joined else rest.pop(0)))
        else:
            die(f"{option} has no counterpart in a pod")
    return found, plain + rest


def ask(*arguments: str) -> list[dict]:
    """
    Args:
        arguments: what ``kubectl get`` is asked for.

    Returns:
        Every object it found.
    """
    call = ["kubectl", "get", *arguments, "--ignore-not-found", "--output", "json"]
    done = subprocess.run(
        call, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, check=False
    )
    if done.returncode:
        raise SystemExit(done.returncode)
    answer = json.loads(done.stdout.strip() or "{}")
    return answer.get("items", [answer] if answer else [])


def find(target: str, behind: bool = False) -> dict:
    """
    Args:
        target: ``<role>/<service>`` or ``<service>.<role>.svc``.
        behind: whether a Service without a workload of its name counts as well. An
            operator runs the pods behind it, such as the writer of a database.

    Returns:
        The workload as the cluster reports it. The name of a Job ends in a digest
        of its settings, so it is found by its label, and the newest one counts.
    """
    role, slash, service = target.partition("/")
    if not slash:
        service, _, role = target.removesuffix(".svc").partition(".")
    space = ("--namespace", role)
    found = ask(*space, *(f"{kind}/{service}" for kind in KINDS)) or sorted(
        ask(*space, "jobs", "--selector", f"{SERVICE_LABEL}={service}"),
        key=lambda job: job["metadata"]["creationTimestamp"],
        reverse=True,
    )
    if not found and behind and not slash:
        named = ask(*space, f"service/{service}")
        found = [one for one in named if one["spec"].get("selector")]
    if not found:
        die(f"No such container: {target}", 1)
    return found[0]


def find_lasting(target: str, call: str, behind: bool = False) -> dict:
    """
    Args:
        target: as in ``find``.
        call: the subcommand that needs a container which stays.
        behind: as in ``find``.

    Returns:
        The workload, never a Job.
    """
    workload = find(target, behind)
    if workload["kind"] == "Job":
        die(
            f"{target} runs once and ends, so container {call} has nothing to act on; "
            f"read what it did with container logs {target}",
            1,
        )
    return workload


def where(workload: dict) -> list[str]:
    """
    Args:
        workload: what ``find`` returned.

    Returns:
        The arguments with which kubectl finds it.
    """
    named = workload["metadata"]
    kind = workload["kind"].lower()
    return ["--namespace", named["namespace"], f"{kind}/{named['name']}"]


def copies(workload: dict) -> list[list[str]]:
    """
    Args:
        workload: what ``find`` returned.

    Returns:
        The arguments that name each pod a command has to run in: one pod of a
        Deployment or behind a Service, which kubectl picks, and all of a DaemonSet
        that run a container. Empty when none does.
    """
    space = ["--namespace", workload["metadata"]["namespace"]]
    chosen = workload["spec"]["selector"]
    labels = chosen if workload["kind"] == "Service" else chosen["matchLabels"]
    selector = ",".join(f"{name}={value}" for name, value in labels.items())
    up = {
        pod["metadata"]["name"]: any(
            "running" in container.get("state", {})
            for container in pod["status"].get("containerStatuses", [])
        )
        for pod in ask(*space, "pods", "--selector", selector)
        if "deletionTimestamp" not in pod["metadata"]
    }
    if workload["kind"] != "DaemonSet":
        return [where(workload)] if any(up.values()) else []
    down = [name for name, runs in up.items() if not runs]
    if down:
        print(
            f"[container] left out, its container is not up: {', '.join(down)}",
            file=sys.stderr,
        )
    return [[*space, f"pod/{name}"] for name, runs in up.items() if runs]


def become(call: list[str]) -> NoReturn:
    os.execvp(call[0], call)  # noqa: S606  list-form exec, no shell on this host


def pod_program(ending: str) -> str:
    """
    Args:
        ending: what follows the name of this program in the name of the file.

    Returns:
        What the shell in the container runs: the file beside this one, from its
        first line that is no comment.
    """
    here = Path(__file__)
    lines = here.with_name(here.stem + ending).read_text().splitlines(keepends=True)
    return "".join(dropwhile(lambda line: line.startswith("#"), lines))


def prologue(variables: list[str]) -> bytes:
    """
    Args:
        variables: each ``KEY=value``, or ``KEY`` for the caller's own value.

    Returns:
        One line per variable for ``printf %b``, then a line that holds ``--``.
    """
    lines = []
    for item in variables:
        name, joined, value = item.partition("=")
        if not NAME.fullmatch(name):
            die("a variable for a pod is named with letters, digits and _ only")
        given = value if joined else os.environ.get(name)
        if given is not None:
            lines.append(f"{name}={given}".replace("\\", r"\\").replace("\n", r"\n"))
    return os.fsencode("".join(f"{line}\n" for line in [*lines, "--"]))


def send(calls: list[list[str]], given: Input | None) -> None:
    """
    Args:
        calls: the command for each pod, one after the other.
        given: the input; None hands on the one of this program as it is.
    """
    alone = len(calls) == 1
    if alone:
        signal.signal(signal.SIGTERM, signal.SIG_DFL)
    for call in calls:
        if given is not None:
            feed(given)
        if alone:
            become(call)
        run(call)


def in_shell(ending: str, *arguments: str) -> list[str]:
    """
    Args:
        ending: as in ``pod_program``.
        arguments: what the program in that file gets.

    Returns:
        The call of a shell in the container that runs it.
    """
    return ["sh", "-c", pod_program(ending), "sh", *arguments]


def run_exec(argv: list[str]) -> None:
    options, rest = split(argv, EXEC_VALUES, EXEC_SWITCHES)
    if len(rest) < 2:
        die("usage: container exec [options] <role>/<service> <command>")
    target, *inner = rest
    switches = [name for name, _ in options if name.startswith("-")]
    interactive, terminal = (letter in "".join(switches) for letter in "it")
    shell = len(switches) < len(options)
    if shell and terminal:
        die("-t cannot be combined with -e, -u or -w in a pod")
    head = b""
    if shell:
        head = prologue([value for name, value in options if name == "env"])
        switches = ["-i"]
    pods = copies(find_lasting(target, "exec", behind=True))
    if not pods:
        die(f"{target} is not running", 1)
    given = input_of(head, interactive and not terminal, len(pods) > 1)
    if given and given.held:
        inner = in_shell("-input.sh", target if given.mark else "", *inner)
    if shell:
        user, folder = (dict(options).get(name, "") for name in ("user", "folder"))
        inner = in_shell(".sh", user, folder, target, *inner)
    send([["kubectl", "exec", *switches, *pod, "--", *inner] for pod in pods], given)


def is_up(workload: dict) -> bool:
    """
    Args:
        workload: what ``find`` returned.

    Returns:
        Whether every copy runs the newest version and answers its health check.
    """
    status = workload.get("status", {})
    if workload["kind"] == "DaemonSet":
        wanted = status.get("desiredNumberScheduled", 0)
        updated = running = status.get("updatedNumberScheduled", 0)
        available = status.get("numberAvailable", 0)
    else:
        wanted = workload["spec"].get("replicas", 1)
        updated = status.get("updatedReplicas", 0)
        running = status.get("replicas", 0)
        available = status.get("availableReplicas", 0)
    return (
        wanted > 0
        and status.get("observedGeneration", 0) >= workload["metadata"]["generation"]
        and updated >= wanted
        and running <= updated
        and available >= wanted
    )


def states(workload: dict) -> dict[str, str]:
    """
    Args:
        workload: what ``find`` returned.

    Returns:
        The value of each field of ``.State`` that has a counterpart. A Job has no
        health, as a container without a health check has none.
    """
    if workload["kind"] != "Job":
        up = is_up(workload)
        return {field: words[up] for field, words in STATES.items()}
    status = workload.get("status", {})
    ended = any(
        item["type"] in ("Complete", "Failed") and item["status"] == "True"
        for item in status.get("conditions", [])
    )
    runs = not ended and status.get("active", 0) > 0
    return {
        "Restarting": "false",
        "Running": str(runs).lower(),
        "Status": "exited" if ended else "running" if runs else "created",
    }


def run_inspect(argv: list[str]) -> None:
    named = {"--type": "type", "-f": "format", "--format": "format"}
    options, rest = split(argv, named, mixed=True)
    if len(rest) != 1:
        die(
            "usage: container inspect --type container [--format <text>] <role>/<service>"
        )
    workload = find(rest[0])
    template = dict(options).get("format")
    if template is None:
        print(json.dumps(workload, indent=4))
        return
    known = states(workload)
    answer = FIELD.sub(lambda field: known.get(field[1], field[0]), template)
    if "{{" in answer:
        die(f"a pod has no counterpart of {answer[answer.index('{{') :]}")
    print(answer)


def limit(name: str, value: str) -> str:
    """
    Args:
        name: ``--since`` or ``--tail``.
        value: a number of lines, a duration such as ``10m``, or a Unix time.

    Returns:
        The option of ``kubectl logs``, which takes a date where ``docker`` takes a
        Unix time.
    """
    if name != "--since" or not UNIX_TIME.fullmatch(value):
        return f"{name}={value}"
    began = time.gmtime(float(value))
    return f"--since-time={time.strftime('%Y-%m-%dT%H:%M:%SZ', began)}"


def run_logs(argv: list[str]) -> None:
    options, rest = split(argv, {"--since": "--since", "--tail": "--tail"}, mixed=True)
    if len(rest) != 1:
        die("usage: container logs [--since <time>] [--tail <n>] <role>/<service>")
    limits = [limit(name, value) for name, value in options]
    workload = find(rest[0])
    every = ["--all-pods"] if workload["kind"] == "DaemonSet" else []
    become(["kubectl", "logs", *limits, *every, *where(workload)])


def restart(targets: list[str], wait: bool) -> None:
    """
    Args:
        targets: each ``<role>/<service>``.
        wait: whether to return only when every pod is back.
    """
    places = [where(find_lasting(target, "restart")) for target in targets]
    for place in places:
        run(["kubectl", "rollout", "restart", *place])
    for place in places if wait else ():
        run(["kubectl", "rollout", "status", *place, "--timeout", RESTART_LIMIT])


def run_restart(argv: list[str]) -> None:
    _, targets = split(argv, {}, mixed=True)
    if not targets:
        die("usage: container restart <role>/<service> ...")
    restart(targets, wait=True)


def run_service(argv: list[str]) -> None:
    if argv[:1] != ["update"]:
        die(f"container service {' '.join(argv[:1])} has no counterpart in a pod")
    switches = {"--force": "--force", "--detach": "--detach"}
    options, targets = split(argv[1:], {}, switches, mixed=True)
    if ("--force", "") not in options or len(targets) != 1:
        die("usage: container service update [--detach] --force <role>/<service>")
    restart(targets, wait=("--detach", "") not in options)


RUNS = {
    "exec": run_exec,
    "inspect": run_inspect,
    "logs": run_logs,
    "restart": run_restart,
    "service": run_service,
}


def main() -> None:
    if len(sys.argv) > 1 and sys.argv[1] in INSTEAD:
        die(
            f"a pod knows no {sys.argv[1]}, the cluster would start it anew; "
            f"use container {INSTEAD[sys.argv[1]]}"
        )
    if len(sys.argv) < 2 or sys.argv[1] not in RUNS:
        die(f"usage: container {'|'.join(RUNS)} ... <role>/<service> ...")
    if not shutil.which("kubectl"):
        die("kubectl not found", 127)
    signal.signal(signal.SIGTERM, lambda number, _: sys.exit(128 + number))
    if sys.stdin is None:
        os.open(os.devnull, os.O_RDONLY)
    RUNS[sys.argv[1]](sys.argv[2:])


if __name__ == "__main__":
    main()
