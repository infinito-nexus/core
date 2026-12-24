#!/usr/bin/env python3
"""Do ``docker exec``, ``inspect``, ``logs`` and ``restart`` for the pods of the cluster.

The container wrapper hands over every such call whose target carries a slash,
which no Docker container name does: ``<role>/<service>``.

Kubernetes puts the command line of an exec into the address of a request, where
the audit log of the cluster keeps it, and it knows neither variables nor another
user. ``-e``, ``-u`` and ``-w`` are therefore done by a shell in the container.
It reads the variables from the first lines of its input, so that no value shows
up in a process list or a log.

Args:
    argv: the subcommand and its arguments, as ``docker`` takes them.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from typing import NoReturn

SHELL = r"""
_die() { echo "[container] $1" >&2; exit 126; }
while :; do
  IFS= read -r _line || _die "the input ended before the variables did"
  [ -n "$_line" ] || break
  _line=$(printf '%b.' "$_line")
  export "${_line%.}"
done
_user=$1 _folder=$2 _where=$3
shift 3
[ -z "$_folder" ] || cd "$_folder" || exit 126
[ -n "$_user" ] || exec "$@"
_name=${_user%%:*}
_wanted=$(id -u "$_name" 2>/dev/null) || _wanted=$_name
_own=$(id -u)
[ "$_own" != "$_wanted" ] || exec "$@"
if [ "$_own" = 0 ] && _name=$(id -nu "$_name" 2>/dev/null); then
  exec su -s /bin/sh -c 'exec "$0" "$@"' -- "$_name" "$@"
fi
_die "$_where runs as user $_own and cannot switch to $_user; let the role run its container as that user"
"""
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
RESTART_LIMIT = "10m"


def die(message: str, code: int = 2) -> NoReturn:
    print(f"[container] {message}", file=sys.stderr)
    raise SystemExit(code)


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


def where(target: str) -> list[str]:
    """
    Args:
        target: ``<role>/<service>``.

    Returns:
        The arguments with which kubectl finds it.
    """
    role, _, service = target.partition("/")
    return ["--namespace", role, f"deployment/{service}"]


def become(call: list[str]) -> NoReturn:
    os.execvp(call[0], call)  # noqa: S606  list-form exec, no shell on this host


def prologue(variables: list[str]) -> bytes:
    """
    Args:
        variables: each ``KEY=value``, or ``KEY`` for the caller's own value.

    Returns:
        One line per variable for ``printf %b``, then an empty line.
    """
    lines = []
    for item in variables:
        name, joined, value = item.partition("=")
        if not NAME.fullmatch(name):
            die("a variable for a pod is named with letters, digits and _ only")
        given = value if joined else os.environ.get(name)
        if given is not None:
            lines.append(f"{name}={given}".replace("\\", r"\\").replace("\n", r"\n"))
    return os.fsencode("".join(f"{line}\n" for line in [*lines, ""]))


def feed(head: bytes, interactive: bool) -> None:
    """Make stdin deliver *head* and then, if asked for, what it held before.

    Args:
        head: the bytes that come first.
        interactive: whether the original input follows.
    """
    store = os.memfd_create("variables")
    with os.fdopen(os.dup(store), "wb") as target:
        target.write(head)
    os.lseek(store, 0, os.SEEK_SET)
    if interactive:
        both = subprocess.Popen(
            ["cat", f"/dev/fd/{store}", "-"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            pass_fds=(store,),
        )
        store = both.stdout.fileno()
    os.dup2(store, 0)


def run_exec(argv: list[str]) -> None:
    options, rest = split(argv, EXEC_VALUES, EXEC_SWITCHES)
    if len(rest) < 2:
        die("usage: container exec [options] <role>/<service> <command>")
    target, *inner = rest
    switches = [name for name, _ in options if name.startswith("-")]
    values: dict[str, list[str]] = {"env": [], "user": [], "folder": []}
    for name, value in options:
        if name in values:
            values[name].append(value)
    if any(values.values()):
        if any("t" in switch for switch in switches):
            die("-t cannot be combined with -e, -u or -w in a pod")
        user, folder = ((values[key] or [""])[-1] for key in ("user", "folder"))
        inner = ["sh", "-c", SHELL, "sh", user, folder, target, *inner]
        feed(prologue(values["env"]), "-i" in switches)
        switches = ["-i"]
    become(["kubectl", "exec", *switches, *where(target), "--", *inner])


def is_up(deployment: dict) -> bool:
    """
    Args:
        deployment: what the cluster says about it.

    Returns:
        Whether every copy runs the newest version and answers its health check.
    """
    status = deployment.get("status", {})
    wanted = deployment["spec"].get("replicas", 1)
    updated = status.get("updatedReplicas", 0)
    return (
        wanted > 0
        and status.get("observedGeneration", 0) >= deployment["metadata"]["generation"]
        and updated >= wanted
        and status.get("replicas", 0) <= updated
        and status.get("availableReplicas", 0) >= wanted
    )


def run_inspect(argv: list[str]) -> None:
    named = {"--type": "type", "-f": "format", "--format": "format"}
    options, rest = split(argv, named, mixed=True)
    if len(rest) != 1:
        die(
            "usage: container inspect --type container [--format <text>] <role>/<service>"
        )
    call = ["kubectl", "get", *where(rest[0]), "--output", "json"]
    done = subprocess.run(call, stdout=subprocess.PIPE, check=False)
    if done.returncode:
        raise SystemExit(done.returncode)
    template = dict(options).get("format")
    if template is None:
        print(done.stdout.decode(), end="")
        return
    up = is_up(json.loads(done.stdout))
    answer = FIELD.sub(
        lambda field: STATES[field[1]][up] if field[1] in STATES else field[0], template
    )
    if "{{" in answer:
        die(f"a pod has no counterpart of {answer[answer.index('{{') :]}")
    print(answer)


def run_logs(argv: list[str]) -> None:
    options, rest = split(argv, {"--since": "--since", "--tail": "--tail"}, mixed=True)
    if len(rest) != 1:
        die("usage: container logs [--since <time>] [--tail <n>] <role>/<service>")
    limits = [f"{name}={value}" for name, value in options]
    become(["kubectl", "logs", *limits, *where(rest[0])])


def run_restart(argv: list[str]) -> None:
    _, targets = split(argv, {}, mixed=True)
    if not targets:
        die("usage: container restart <role>/<service> ...")
    calls = [
        ["kubectl", "rollout", step, *where(target), *limit]
        for step, limit in (("restart", []), ("status", ["--timeout", RESTART_LIMIT]))
        for target in targets
    ]
    for call in calls[:-1]:
        code = subprocess.run(call, check=False).returncode
        if code:
            raise SystemExit(code)
    become(calls[-1])


RUNS = {
    "exec": run_exec,
    "inspect": run_inspect,
    "logs": run_logs,
    "restart": run_restart,
}


def main() -> None:
    if len(sys.argv) < 2 or sys.argv[1] not in RUNS:
        die(f"usage: container {'|'.join(RUNS)} ... <role>/<service> ...")
    if not shutil.which("kubectl"):
        die("kubectl not found", 127)
    RUNS[sys.argv[1]](sys.argv[2:])


if __name__ == "__main__":
    main()
