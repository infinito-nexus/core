#!/usr/bin/env python3
"""SPOT rescue diagnostics, called ONLY by the CI workflows on failure (never
from Ansible ``rescue:`` blocks; the lint forbids those).

Captures a full failure snapshot on the current level (all containers with
their logs and inspect, all swarm services with ps and logs, the systemd
journal, host resources), then RECURSES: it copies itself and its sibling
modules (``best_effort``, ``host``, ``trust_bundle``) into every running container that carries
python3 and a container runtime (DiD) and repeats the capture there, pulling each
nested snapshot back under ``containers/<name>/nested/`` - from the outermost
caller down to the deepest runtime, however deep the nesting goes.
``RESCUE_SEEN`` carries the ids already entered, so a runtime that lists itself
is cut as a cycle. ``RESCUE_DEADLINE`` (optional epoch, handed down every level)
caps each command and skips it once past.

Every collector is best-effort: a missing source must never abort the capture.
``INFINITO_RESCUE_DIAGNOSTICS_DIR`` and ``INFINITO_DNS53_SAMPLER_LOG`` are
required and never defaulted here, so ``group_vars/all/05_paths.yml`` stays the
one source. Prints one summary and ALWAYS exits 1 so a failure stays a failure.

Usage:
    container.py [APP_ID] [CONTEXT]
"""

from __future__ import annotations

import contextlib
import os
import shutil
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import best_effort
import host
import trust_bundle

_PROBE_TIMEOUT = 30
_NESTED_TIMEOUT = 600
_PULL_SHARE = 0.2
_TAR_TIMEOUT = 300
_SELF_DIR_IN_CONTAINER = "/tmp/rescue-self"  # noqa: S108 - fixed staging path inside the inspected container
_LOCAL_DUMPS_ENV = "INFINITO_RESCUE_LOCAL_DUMPS_DIR"
_APP_LOG_TAIL = "find /var/log /var/www /opt /srv -xdev -type f -name '*.log' -size -20971520c -mmin -360 -exec sh -c 'echo \"===== $1\"; tail -n 400 \"$1\"' _ {} ';'"


def runtime_bin() -> str | None:
    return shutil.which("container") or shutil.which("docker")


def collect_local_dumps(out: Path) -> None:
    """Copy the in-play role dumps next to the snapshot.

    ``out`` itself lives under the dump dir (both derive from
    INFINITO_RESCUE_DIAGNOSTICS_DIR), so the walk must skip its own
    output subtree or copytree recurses into the growing destination
    until ENAMETOOLONG."""
    configured = os.environ.get(_LOCAL_DUMPS_ENV)
    if not configured:
        return
    src = Path(configured)
    if not src.is_dir():
        return
    out_resolved = out.resolve()

    def _skip_own_output(dirpath: str, names: list[str]) -> list[str]:
        skipped = []
        for entry in names:
            p = (Path(dirpath) / entry).resolve()
            if p == out_resolved or out_resolved.is_relative_to(p):
                skipped.append(entry)
        return skipped

    with contextlib.suppress(OSError):
        shutil.copytree(
            src, out / "local-dumps", dirs_exist_ok=True, ignore=_skip_own_output
        )


def collect_networks(out: Path, rt: str) -> None:
    """Dump the network definitions behind every container's resolver.

    A container resolves through the runtime's embedded server on 127.0.0.11,
    which forwards to whatever the network was created with, so ``inspect`` on
    the container shows the address but never the forwarder behind it.
    """
    best_effort.capture(out, "networks.txt", [rt, "network", "ls"])
    for net in best_effort.list_lines([rt, "network", "ls", "--format", "{{.Name}}"]):
        best_effort.capture(
            out / "networks",
            f"{best_effort.sanitize(net)}.inspect.json",
            [rt, "network", "inspect", net],
        )


def collect_container_logs(out: Path, rt: str) -> list[str]:
    """Args:
        out: the snapshot dir.
        rt: the container runtime binary.

    Returns:
        The names of all containers, each with its log and inspect captured.
    """
    containers = best_effort.list_lines([rt, "ps", "-a", "--format", "{{.Names}}"])
    for name in containers:
        safe = best_effort.sanitize(name)
        best_effort.capture(out / "containers", f"{safe}.log", [rt, "logs", name])
        best_effort.capture(
            out / "containers", f"{safe}.inspect.json", [rt, "inspect", name]
        )
    return containers


def collect_trust_bundle(out: Path, rt: str, name: str) -> None:
    report = Path(
        trust_bundle.__file__
    ).read_bytes()  # nocheck: cache-read - one-shot copy into the container
    result = best_effort.run(
        [rt, "exec", "-i", name, "python3", "-I", "-", "/proc/1/environ"],
        timeout=_PROBE_TIMEOUT,
        stdin=report,
    )
    best_effort.record(
        out / "containers" / f"{best_effort.sanitize(name)}.trust-bundle.txt",
        result.stdout + result.stderr,
        result.returncode,
    )


def collect_runtime(
    out: Path, rt: str, containers: list[str]
) -> tuple[list[str], list[str]]:
    best_effort.capture(out, "runtime.txt", [rt, "info"])
    best_effort.capture(out, "stats.txt", [rt, "stats", "--no-stream", "--no-trunc"])
    best_effort.capture(out, "containers.txt", [rt, "ps", "-a"])
    best_effort.capture(out, "runtime-df.txt", [rt, "system", "df", "-v"])
    best_effort.capture(out, "volumes.txt", [rt, "volume", "ls"])
    best_effort.capture(
        out, "images.txt", [rt, "image", "ls", "--digests", "--no-trunc"]
    )
    best_effort.capture(out, "nodes.txt", [rt, "node", "ls"])
    collect_networks(out, rt)
    best_effort.capture(
        out,
        "journal-daemon.txt",
        ["journalctl", "-b", "-u", "docker", "-u", "containerd", "--no-pager"],
        timeout=best_effort.JOURNAL_TIMEOUT,
    )
    best_effort.capture(
        out,
        "journal-kill-markers.txt",
        ["journalctl", "-b", "-t", "infinito-kill", "--no-pager"],
        timeout=best_effort.JOURNAL_TIMEOUT,
    )
    best_effort.capture(
        out / "containers",
        "_events.txt",
        ["timeout", "--foreground", "15", rt, "events", "--since", "6h"],
        timeout=40,
    )
    for name in containers:
        safe = best_effort.sanitize(name)
        for suffix, argv, probe_timeout in (
            ("resolv-conf.txt", ["cat", "/etc/resolv.conf"], _PROBE_TIMEOUT),
            (
                "systemctl.txt",
                ["systemctl", "status", "--all", "--no-pager"],
                _PROBE_TIMEOUT,
            ),
            (
                "journal.txt",
                ["journalctl", "-b", "--no-pager"],
                best_effort.EXEC_TIMEOUT,
            ),
            ("app-logs.txt", ["sh", "-c", _APP_LOG_TAIL], _PROBE_TIMEOUT),
        ):
            best_effort.capture(
                out / "containers",
                f"{safe}.{suffix}",
                [rt, "exec", name, *argv],
                timeout=probe_timeout,
            )
        collect_trust_bundle(out, rt, name)
        if "postgres" in name:
            best_effort.capture(
                out / "containers",
                f"{safe}.pg_stat_activity.txt",
                [
                    rt,
                    "exec",
                    name,
                    "psql",
                    "-U",
                    "postgres",
                    "-c",
                    "SELECT pid, usename, datname, state, wait_event_type, backend_start, query_start, left(query, 120) AS query FROM pg_stat_activity ORDER BY backend_start;",
                ],
            )
    best_effort.capture(out, "services.txt", [rt, "service", "ls"])
    services = best_effort.list_lines([rt, "service", "ls", "--format", "{{.Name}}"])
    for svc in services:
        safe = best_effort.sanitize(svc)
        for suffix, argv in (
            ("ps.txt", ["service", "ps", "--no-trunc", svc]),
            ("log", ["service", "logs", "--no-task-ids", svc]),
        ):
            best_effort.capture(out / "services", f"{safe}.{suffix}", [rt, *argv])
    return containers, services


def _container_can_recurse(rt: str, name: str) -> bool:
    probe = best_effort.run(
        [
            rt,
            "exec",
            name,
            "sh",
            "-c",
            "command -v python3 >/dev/null 2>&1 && { command -v docker >/dev/null 2>&1 || command -v container >/dev/null 2>&1; }",
        ]
    )
    return probe.returncode == 0


def _copy_into(rt: str, name: str, module: Path) -> bool:
    copied = best_effort.run(
        [
            rt,
            "exec",
            "-i",
            name,
            "sh",
            "-c",
            f"mkdir -p {_SELF_DIR_IN_CONTAINER} && cat > {_SELF_DIR_IN_CONTAINER}/{module.name}",
        ],
        stdin=module.read_bytes(),  # nocheck: cache-read - one-shot self-copy into the container; binary-safe and never re-read
    )
    return copied.returncode == 0


def _nested_deadline(left: int) -> str:
    """Args:
        left: the nested captures still to run, this one included.

    Returns:
        The epoch this nested capture ends by: an equal share of the time
        left before ``RESCUE_DEADLINE``, less the pull of its snapshot; empty
        without a deadline.
    """
    raw = os.environ.get(best_effort.DEADLINE_ENV, "")
    if not raw:
        return ""
    now = time.time()
    share = max(float(raw) - now, 0.0) / max(left, 1)
    return str(int(now + share * (1 - _PULL_SHARE)))


def recurse(
    out: Path,
    rt: str,
    app_id: str,
    context: str,
    depth: int,
    seen: list[str],
    stamp: str,
) -> int:
    self_path = Path(__file__).resolve()
    if not self_path.is_file():
        return 0
    modules = (
        self_path,
        Path(best_effort.__file__).resolve(),
        Path(host.__file__).resolve(),
        Path(trust_bundle.__file__).resolve(),
    )
    nested_n = 0
    nested_out = f"/tmp/rescue-nested-{stamp}-{os.getpid()}"  # noqa: S108 - staging dir inside the inspected container, removed after the tar pull
    candidates = []
    for name in best_effort.list_lines([rt, "ps", "--format", "{{.Names}}"]):
        cid = "".join(
            best_effort.list_lines([rt, "inspect", "--format", "{{.Id}}", name])
        )
        if cid and cid not in seen and _container_can_recurse(rt, name):
            candidates.append((name, cid))
    for index, (name, cid) in enumerate(candidates):
        if not all(_copy_into(rt, name, module) for module in modules):
            continue
        best_effort.run(
            [
                rt,
                "exec",
                "-e",
                f"INFINITO_RESCUE_DIAGNOSTICS_DIR={nested_out}",
                "-e",
                f"RESCUE_DEPTH={depth + 1}",
                "-e",
                "RESCUE_SEEN=" + ",".join([*seen, cid] if cid else seen),
                "-e",
                f"{best_effort.DEADLINE_ENV}={_nested_deadline(len(candidates) - index)}",
                "-e",
                f"{_LOCAL_DUMPS_ENV}={os.environ.get(_LOCAL_DUMPS_ENV, '')}",
                "-e",
                f"INFINITO_DNS53_SAMPLER_LOG={os.environ['INFINITO_DNS53_SAMPLER_LOG']}",
                name,
                "python3",
                f"{_SELF_DIR_IN_CONTAINER}/{self_path.name}",
                app_id,
                f"nested in {name}" + (f"; {context}" if context else ""),
            ],
            timeout=_NESTED_TIMEOUT,
        )
        dest = out / "containers" / best_effort.sanitize(name) / "nested"
        dest.mkdir(parents=True, exist_ok=True)
        tar = best_effort.run(
            [rt, "exec", name, "tar", "-C", nested_out, "-cf", "-", "."],
            timeout=_TAR_TIMEOUT,
        )
        if tar.returncode == 0 and tar.stdout:
            best_effort.run(
                ["tar", "-C", str(dest), "-xf", "-"],
                stdin=tar.stdout,
                timeout=_TAR_TIMEOUT,
            )
        best_effort.run(
            [rt, "exec", name, "rm", "-rf", nested_out, _SELF_DIR_IN_CONTAINER]
        )
        nested_n += 1
    return nested_n


def main(argv: list[str]) -> int:
    app_id = argv[1] if len(argv) > 1 else "unknown"
    context = argv[2] if len(argv) > 2 else ""
    out_base = os.environ.get("INFINITO_RESCUE_DIAGNOSTICS_DIR")
    if not out_base:
        print(
            "INFINITO_RESCUE_DIAGNOSTICS_DIR not set (SPOT: group_vars/all/05_paths.yml)",
            file=sys.stderr,
        )
        return 1
    depth = int(os.environ.get("RESCUE_DEPTH", 0))
    seen = [cid for cid in os.environ.get("RESCUE_SEEN", "").split(",") if cid]
    stamp = datetime.now(tz=UTC).strftime("%Y%m%d%H%M%SZ")
    out = Path(out_base) / f"{app_id}-{stamp}-{os.getpid()}"
    out.mkdir(parents=True, exist_ok=True)

    rt = runtime_bin()
    containers = collect_container_logs(out, rt) if rt else []
    host.collect_host(out, app_id, context, stamp)
    collect_local_dumps(out)
    services: list[str] = []
    nested_n = 0
    if rt:
        containers, services = collect_runtime(out, rt, containers)
        nested_n = recurse(out, rt, app_id, context, depth, seen, stamp)

    print(
        f"🩺 Rescue diagnostics for '{app_id}'" + (f" ({context})" if context else "")
    )
    print(f"   snapshot: {out}")
    print(
        f"   captured: {len(containers)} container(s), {len(services)} service(s), "
        f"{nested_n} nested runtime(s) at depth {depth}, journal + host resources"
    )
    if not os.environ.get(_LOCAL_DUMPS_ENV):
        print(f"   {_LOCAL_DUMPS_ENV} unset: in-play role dumps were not collected")
    print("   full detail in the uploaded rescue-diagnostics artifact")
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
