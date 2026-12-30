#!/usr/bin/env python3
# nocheck: file-size tasks/00_core.yml copies this file alone to BIN_CONTAINER, so a sibling module would have to be installed on PATH beside the executable to be importable at runtime
from __future__ import annotations

import argparse
import fcntl
import json
import os
import re
import select
import shlex
import stat
import struct
import subprocess
import sys
import termios
import time
from itertools import pairwise
from pathlib import Path


def die(msg: str, code: int = 2) -> None:
    print(f"[container] {msg}", file=sys.stderr)
    raise SystemExit(code)


def warn(msg: str) -> None:
    print(f"[container][WARN] {msg}", file=sys.stderr)


def must_exist(path: str, label: str) -> str:
    p = Path(path)
    if not p.is_file():
        die(f"{label} is not a regular file: {path}")
    return str(p)


FLAGS_TAKE_VALUE = {
    "-e",
    "--env",
    "--env-file",
    "--network",
    "--name",
    "-v",
    "--volume",
    "-u",
    "--user",
    "-w",
    "--workdir",
    "--entrypoint",
    "-p",
    "--publish",
    "--security-opt",
    "--add-host",
    "--dns",
    "--dns-search",
    "--dns-option",
    "--label",
    "-l",
    "--hostname",
    "-h",
    "--platform",
    "--restart",
    "--pull",
    "--runtime",
    "--ipc",
    "--pid",
    "--cap-add",
    "--cap-drop",
    "--mount",
    "--gpus",
    "--group-add",
    "--shm-size",
    "--stop-timeout",
    "--stop-signal",
    "--log-driver",
    "--log-opt",
}


def split_docker_run_argv(argv: list[str]) -> tuple[list[str], list[str]]:
    """
    Split argv into:
      - run_opts: docker run options (everything before IMAGE)
      - image_and_args: [IMAGE, ...ARGS]
    """
    if not argv:
        die("Usage: container run [docker-run-flags...] IMAGE [COMMAND/ARGS...]")

    run_opts: list[str] = []
    i = 0

    while i < len(argv):
        a = argv[i]

        if a == "--":
            run_opts.append(a)
            i += 1
            break

        if a.startswith("-"):
            run_opts.append(a)
            if a in FLAGS_TAKE_VALUE:
                i += 1
                if i >= len(argv):
                    die(f"docker run flag requires a value: {a}")
                run_opts.append(argv[i])
            i += 1
            continue

        break

    if i >= len(argv):
        die("Missing IMAGE argument")

    return run_opts, argv[i:]


def extract_entrypoint(run_opts: list[str]) -> tuple[list[str], str | None]:
    """
    Remove --entrypoint from run_opts and return (new_opts, entrypoint_value).
    Supports:
      --entrypoint sh
      --entrypoint=sh
    """
    out: list[str] = []
    entrypoint: str | None = None
    i = 0

    while i < len(run_opts):
        a = run_opts[i]

        if a == "--entrypoint":
            if i + 1 >= len(run_opts):
                die("--entrypoint requires a value")
            entrypoint = run_opts[i + 1]
            i += 2
            continue

        if a.startswith("--entrypoint="):
            entrypoint = a.split("=", 1)[1]
            i += 1
            continue

        out.append(a)
        i += 1

    return out, entrypoint


def extract_pull_policy(run_opts: list[str]) -> str:
    """
    Supported:
      --pull always|missing|never
      --pull=always|missing|never
    Default: "missing"
    """
    policy = "missing"
    i = 0

    while i < len(run_opts):
        a = run_opts[i]

        if a == "--pull":
            if i + 1 < len(run_opts):
                policy = str(run_opts[i + 1]).strip() or policy
            i += 2
            continue

        if a.startswith("--pull="):
            policy = a.split("=", 1)[1].strip() or policy
            i += 1
            continue

        i += 1

    policy = policy.lower()
    if policy not in {"always", "missing", "never"}:
        policy = "missing"
    return policy


PULL_RETRY_DELAYS = (10, 20, 40)
PULL_NETWORK_FAULTS = (
    "Client.Timeout exceeded",
    "TLS handshake timeout",
    "i/o timeout",
    "connection reset by peer",
)


def docker_pull(image: str) -> None:
    for delay in (*PULL_RETRY_DELAYS, None):
        try:
            p = subprocess.run(
                ["docker", "pull", image],
                check=False,
                capture_output=True,
                text=True,
            )
        except FileNotFoundError:
            die("docker not found. Please install Docker.", code=127)

        if p.returncode == 0:
            return
        msg = (p.stderr or p.stdout or "").strip()
        if delay is None or not any(fault in msg for fault in PULL_NETWORK_FAULTS):
            die(f"docker pull failed for {image}: {msg}", code=2)
        warn(f"docker pull of {image} hit a network fault, next try in {delay}s: {msg}")
        time.sleep(delay)


def inspect_image_entrypoint(image: str) -> list[str]:
    try:
        p = subprocess.run(
            [
                "docker",
                "image",
                "inspect",
                image,
                "--format",
                "{{json .Config.Entrypoint}}",
            ],
            check=False,
            capture_output=True,
            text=True,
        )
    except FileNotFoundError:
        die("docker not found. Please install Docker.", code=127)

    if p.returncode != 0:
        msg = (p.stderr or p.stdout or "").strip()
        die(f"docker image inspect failed for {image}: {msg}", code=2)

    raw = (p.stdout or "").strip()
    if raw in ("", "null", "None"):
        return []

    try:
        val = json.loads(raw)
    except Exception:
        return []

    if isinstance(val, list):
        return [str(x) for x in val]
    if isinstance(val, str) and val:
        return [val]
    return []


def try_inspect_entrypoint_with_pull(image: str, pull_policy: str) -> list[str]:
    if pull_policy == "always":
        docker_pull(image)

    try:
        return inspect_image_entrypoint(image)
    except SystemExit:
        if pull_policy in {"missing", "always"}:
            docker_pull(image)
            return inspect_image_entrypoint(image)
        raise


def require_ca_env_soft() -> tuple[str, str, str, str, str] | None:
    """
    Return (ca_cert_host, wrapper_host, trust_name, ca_container,
    wrapper_container) or None if CA injection is not available. The two
    container-side paths come from the CA_TRUST group_vars SPOT, forwarded
    as env like the host-side trio.
    """
    ca_host = os.environ.get("CA_TRUST_CERT_HOST", "").strip()
    wrapper_host = os.environ.get("CA_TRUST_WRAPPER_HOST", "").strip()
    trust_name = os.environ.get("CA_TRUST_NAME", "").strip()
    ca_container = os.environ.get("CA_TRUST_CERT_CONTAINER", "").strip()
    wrapper_container = os.environ.get("CA_TRUST_WRAPPER_CONTAINER", "").strip()

    host_missing = []
    if not ca_host:
        host_missing.append("CA_TRUST_CERT_HOST")
    if not wrapper_host:
        host_missing.append("CA_TRUST_WRAPPER_HOST")
    if not trust_name:
        host_missing.append("CA_TRUST_NAME")

    container_missing = []
    if not ca_container:
        container_missing.append("CA_TRUST_CERT_CONTAINER")
    if not wrapper_container:
        container_missing.append("CA_TRUST_WRAPPER_CONTAINER")

    if host_missing:
        warn(
            "CA injection disabled (missing env: "
            + ", ".join(host_missing + container_missing)
            + "). Falling back to plain 'docker run'."
        )
        return None

    if container_missing:
        die(
            "CA injection misconfigured: "
            + ", ".join(container_missing)
            + " not set while the CA_TRUST host env is present. Redeploy the "
            "systemd units / update the caller env to the CA_TRUST group_vars SPOT."
        )

    try:
        ca_host = must_exist(ca_host, "CA trust certificate")
        wrapper_host = must_exist(wrapper_host, "CA trust wrapper script")
    except SystemExit:
        warn(
            "CA injection disabled (CA files not found). Falling back to plain 'docker run'."
        )
        return None

    return ca_host, wrapper_host, trust_name, ca_container, wrapper_container


def exec_docker(cmd: list[str], debug: bool) -> int:
    if debug:
        print(">>> " + " ".join(shlex.quote(x) for x in cmd), file=sys.stderr)

    try:
        returncode = subprocess.run(cmd, check=False).returncode
    except FileNotFoundError:
        die("docker not found. Please install Docker.", code=127)
    except Exception as exc:
        die(f"Unexpected error: {exc}", code=1)
    if returncode < 0:
        print(f"container: docker was killed by signal {-returncode}", file=sys.stderr)
        return 128 - returncode
    return returncode


def container_run(argv: list[str], debug: bool, with_ca: bool) -> int:
    """
    Wrap docker run only if CA injection is available.
    Otherwise fallback to plain docker run.
    """
    if not argv:
        die("Usage: container run [docker-run-flags...] IMAGE [COMMAND/ARGS...]")

    if not with_ca:
        return exec_docker(["docker", "run", *argv], debug=debug)

    ca_env = require_ca_env_soft()
    if not ca_env:
        return exec_docker(["docker", "run", *argv], debug=debug)

    ca_host, wrapper_host, trust_name, ca_container, wrapper_container = ca_env

    run_opts, image_and_args = split_docker_run_argv(argv)
    pull_policy = extract_pull_policy(run_opts)
    run_opts, user_entrypoint = extract_entrypoint(run_opts)

    image = image_and_args[0]
    user_args = image_and_args[1:]

    inject_opts: list[str] = [
        "-v",
        f"{ca_host}:{ca_container}:ro",
        "-v",
        f"{wrapper_host}:{wrapper_container}:ro",
        "-e",
        f"CA_TRUST_CERT={ca_container}",
        "-e",
        f"CA_TRUST_NAME={trust_name}",
        "--entrypoint",
        wrapper_container,
    ]
    extra_opts: list[str] = []
    extra_host = os.environ.get(  # nocheck: environ-get-default  nothing in the repo writes CA_TRUST_CERT_EXTRA_HOST; the path mirrors CA_SRC in roles/svc-cache-package/files/shell/ca.sh, and this file is copied to the target as a stdlib-only script, so it cannot import that constant
        "CA_TRUST_CERT_EXTRA_HOST", "/opt/package-frontend-ca.crt"
    ).strip()
    extra_path = Path(extra_host) if extra_host else None
    if extra_path and extra_path.is_file() and extra_path.stat().st_size > 0:
        extra_container = str(Path(ca_container).parent / "ca-trust-extra.crt")
        extra_opts = [
            "-v",
            f"{extra_host}:{extra_container}:ro",
            "-e",
            f"CA_TRUST_CERT_EXTRA={extra_container}",
        ]

    final_cmd: list[str] = ["docker", "run"]
    final_cmd.extend(run_opts)
    final_cmd.extend(inject_opts)
    final_cmd.extend(extra_opts)
    final_cmd.append(image)

    if user_entrypoint:
        final_cmd.append(user_entrypoint)
        final_cmd.extend(user_args)
    else:
        ep = try_inspect_entrypoint_with_pull(image, pull_policy=pull_policy)
        if not ep:
            warn(
                "Image has no ENTRYPOINT and none was provided. "
                "Injecting CA env vars without entrypoint wrapper."
            )
            ca_inject_opts: list[str] = [
                "-v",
                f"{ca_host}:{ca_container}:ro",
                "-e",
                f"CA_TRUST_CERT={ca_container}",
                "-e",
                f"CA_TRUST_NAME={trust_name}",
                "-e",
                f"NODE_EXTRA_CA_CERTS={ca_container}",
                "-e",
                f"SSL_CERT_FILE={ca_container}",
                "-e",
                f"REQUESTS_CA_BUNDLE={ca_container}",
                "-e",
                f"CURL_CA_BUNDLE={ca_container}",
            ]
            return exec_docker(
                ["docker", "run", *run_opts, *ca_inject_opts, image, *user_args],
                debug=debug,
            )

        final_cmd.extend(ep)
        final_cmd.extend(user_args)

    if debug:
        print(">>> " + " ".join(shlex.quote(x) for x in final_cmd), file=sys.stderr)

    os.execvp(final_cmd[0], final_cmd)  # noqa: S606  list-form exec, argv comes from the wrapper itself
    return 0


def passthrough_any(subcmd: str, argv: list[str], debug: bool) -> int:
    """
    Passthrough for ANY docker subcommand.
    This keeps the wrapper future-proof so new docker subcommands don't require
    code changes as long as callers use `container <subcmd> ...`.
    """
    return exec_docker(["docker", subcmd, *argv], debug=debug)


_EXEC_TIMEOUT_UNITS = {"s": 1, "min": 60, "h": 3600, "d": 86400}


def parse_exec_timeout_seconds(value: str) -> int:
    """Parse a systemd-style duration ('60min', '7d', '45s', '2h') to seconds.

    Args:
        value: duration string; a bare number counts as seconds.

    Returns:
        The duration in whole seconds.
    """
    raw = value.strip()
    for suffix, factor in sorted(_EXEC_TIMEOUT_UNITS.items(), key=lambda i: -len(i[0])):
        if raw.endswith(suffix):
            return int(float(raw[: -len(suffix)])) * factor
    return int(float(raw))


def exec_timeout_prefix() -> list[str]:
    """coreutils timeout prefix for `container exec` from CONTAINER_EXEC_TIMEOUT.

    Returns:
        ['timeout', '--foreground', '--kill-after=15', '<seconds>'] when the
        env var holds a positive duration; [] when it is unset, empty or 0 (no
        limit). Ansible task timeouts are SIGALRM-based and sleep through a
        wedged docker socket; this OS-level kill is the enforcement that still
        fires there.

    ``--foreground`` keeps docker in the caller's process group. Without it
    timeout calls setpgid, and `docker exec -i` reading a controlling tty from
    a background group takes SIGTTIN and stops forever, which is how an
    ansible.builtin.script task over ssh -tt hung for two hours. The cost is
    that the signals reach the direct child only, not a whole tree.
    """
    raw = os.environ.get("CONTAINER_EXEC_TIMEOUT", "").strip()
    if not raw or raw == "0":
        return []
    try:
        seconds = parse_exec_timeout_seconds(raw)
    except ValueError:
        die(f"Invalid CONTAINER_EXEC_TIMEOUT duration: {raw!r}")
    if seconds <= 0:
        return []
    return ["timeout", "--foreground", "--kill-after=15", str(seconds)]


_POD = re.compile(
    r"[a-z0-9][a-z0-9-]*(?:/[a-z0-9][a-z0-9-]*|\.[a-z0-9][a-z0-9-]*\.svc)"
)
_EXEC_VALUE_OPTIONS = frozenset(
    {"-e", "--env", "--env-file", "-u", "--user", "-w", "--workdir", "--detach-keys"}
)

_POD_COMMANDS = frozenset(
    {"inspect", "kill", "logs", "restart", "rm", "service", "start", "stop"}
)


def stdin_exhausted(fd: int = 0) -> bool:
    """Whether *fd* can deliver no byte to `docker exec -i`.

    Args:
        fd: the descriptor to probe without consuming it.

    Returns:
        True for a closed descriptor, /dev/null, a regular file read to its
        end, or a pipe whose writer closed with nothing left in it.
    """
    try:
        st = os.fstat(fd)
    except OSError:
        return True
    if stat.S_ISREG(st.st_mode):
        try:
            return not os.pread(fd, 1, os.lseek(fd, 0, os.SEEK_CUR))
        except OSError:
            return False
    if stat.S_ISCHR(st.st_mode):
        return os.path.samestat(st, Path(os.devnull).stat())
    if not stat.S_ISFIFO(st.st_mode):
        return False
    poller = select.poll()
    poller.register(fd, select.POLLIN)
    events = dict(poller.poll(0)).get(fd, 0)
    pending = struct.unpack("i", fcntl.ioctl(fd, termios.FIONREAD, b"\0" * 4))[0]
    return bool(events & select.POLLHUP) and pending == 0


def drop_interactive(args: list[str]) -> list[str]:
    """Remove `-i`/`--interactive` from the options of a `docker exec` argv.

    Args:
        args: the arguments after `exec`: options, container, command.

    Returns:
        *args* without the interactive flag among the options; the container
        and the command stay untouched.
    """
    kept: list[str] = []
    index = 0
    while index < len(args) and args[index].startswith("-"):
        option = args[index]
        index += 1
        if option in ("-i", "--interactive"):
            continue
        kept.append(option)
        if option in _EXEC_VALUE_OPTIONS and index < len(args):
            kept.append(args[index])
            index += 1
    return kept + args[index:]


def pod_target(cmd: str, args: list[str]) -> str:
    """
    Args:
        cmd: the subcommand.
        args: its arguments.

    Returns:
        The `<role>/<service>` or `<service>.<role>.svc` *args* names; empty
        when it names a container.
    """
    if cmd == "inspect" and "container" not in " ".join(args).replace("=", " ").split():
        return ""
    if cmd == "exec":
        index = 0
        while index < len(args) and args[index].startswith("-"):
            index += 2 if args[index] in _EXEC_VALUE_OPTIONS else 1
        args = args[index : index + 1]
    if cmd == "service":
        words = () if args[:1] == ["create"] else pairwise(args)
        args = [item for before, item in words if before != "--image"]
    return next((item for item in args if _POD.fullmatch(item)), "")


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="container",
        description="Infinito container wrapper (CA-aware docker wrapper).",
    )
    parser.add_argument(
        "--debug", action="store_true", help="Print executed docker commands."
    )
    parser.add_argument(
        "command",
        nargs="?",
        help="Subcommand: run|<any docker subcommand>|docker",
    )
    parser.add_argument("args", nargs=argparse.REMAINDER)

    ns = parser.parse_args()
    debug = bool(ns.debug)
    cmd = (ns.command or "").strip()

    args = list(ns.args)
    if args and args[0] == "--":
        args = args[1:]

    if not cmd:
        parser.print_help()
        return 2

    if cmd == "run":
        return container_run(
            args,
            debug=debug,
            with_ca=os.environ.get("CA_CONTAINER_ENABLED") == "1",
        )

    if cmd == "docker":
        return exec_docker(["docker", *args], debug=debug)

    pod_program = str(Path(__file__).with_name("container-kubernetes"))
    if cmd == "exec":
        if stdin_exhausted():
            args = drop_interactive(args)
        program = pod_program if pod_target(cmd, args) else "docker"
        return exec_docker(
            [*exec_timeout_prefix(), program, "exec", *args], debug=debug
        )

    if cmd in _POD_COMMANDS and pod_target(cmd, args):
        return exec_docker([pod_program, cmd, *args], debug=debug)

    return passthrough_any(cmd, args, debug=debug)


if __name__ == "__main__":
    raise SystemExit(main())
