from __future__ import annotations

import os
import subprocess
import tempfile
import time
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text

GATE = (
    PROJECT_ROOT
    / "roles"
    / "sys-svc-compose"
    / "files"
    / "shell"
    / "swarm"
    / "stack_ready.sh"
)
STUB = """#!/usr/bin/env bash
case "$1 $2" in
"stack services") printf '%s' "${STACK_SERVICES}" ;;
"service inspect")
	case "$4" in
	*UpdatedAt*) printf '%s' "${SERVICE_UPDATED_AT}" ;;
	*StartedAt*)
		[ -n "${INSPECT_STARTEDAT_FAILS}" ] && exit 1
		printf '%s' "${SERVICE_INSPECT}"
		;;
	*) printf '%s' "${SERVICE_INSPECT_PLAIN:-${SERVICE_INSPECT}}" ;;
	esac
	;;
"service logs")
	[ -n "${SERVICE_LOGS_FAILS}" ] && { echo "logs unavailable"; exit 1; }
	printf '%s' "${SERVICE_LOGS}"
	;;
"service ps")
	case "$*" in
	*'{{.Name}}.{{.ID}}'*) printf '%s' "${TASK_CONTAINERS}" ;;
	*'desired-state=running'*)
		printf '%s' "${SERVICE_RUNNING}" | awk -F'|' -v s="$3" '$1 == s { print $2 }'
		;;
	*'{{.Name}}|{{.CurrentState}}|{{.Error}}'*) printf '%s' "${SERVICE_ERRORS}" ;;
	*) printf '%s' "${SERVICE_PS}" ;;
	esac
	;;
esac
exit 0
"""
DIAGNOSE = (
    PROJECT_ROOT / "roles" / "sys-svc-compose" / "files" / "shell" / "diagnose.sh"
)

_TABLES = ("service_ps", "service_errors")
_CLOCK = ("churning", "updated_at")
_BLANK_STUB: dict[str, str | int | bool | None] = {
    "service_ps": "",
    "service_errors": "",
    "service_inspect": "",
    "service_running": "",
    "churning": 0,
    "updated_at": None,
    "deploy_since": "",
    "deployed_services": "",
    "inspect_startedat_fails": False,
    "service_inspect_plain": "",
    "service_logs": "",
    "service_logs_fails": False,
    "task_containers": "",
    "journal": "",
}


def _install_stubs(stub_bin: Path) -> None:
    """
    Args:
        stub_bin: the directory put first on ``PATH``, which receives the stub
            docker, timeout, journalctl and diagnose.
    """
    for name, body in (
        ("docker", STUB),
        ("timeout", '#!/usr/bin/env bash\nshift\nexec "$@"\n'),
        ("journalctl", '#!/usr/bin/env bash\nprintf "%s" "${JOURNAL}"\n'),
        ("diagnose", read_text(str(DIAGNOSE))),
    ):
        (stub_bin / name).write_text(body)
        (stub_bin / name).chmod(0o755)
    (stub_bin / "diagnose.env").write_text("LOG_LINES=50\nDOCKER_TIMEOUT_S=15\n")


def _stub_env(services: str, settings: dict, stub_bin: Path) -> dict[str, str]:
    """
    Args:
        services: ``docker stack services`` table the stub returns.
        settings: every key of ``_BLANK_STUB``, see ``run_gate``.
        stub_bin: the directory holding the stubs.

    Returns:
        The process environment the gate and its stubs read.
    """
    updated_at = settings["updated_at"]
    if updated_at is None:
        updated_at = str(int(time.time()) - settings["churning"])
    env = dict(os.environ)
    for key, value in settings.items():
        if key not in _CLOCK:
            flag = "1" if value else ""
            env[key.upper()] = flag if isinstance(value, bool) else value
    env.update(
        STACK="demo",
        FATAL_GRACE="180",
        STACK_SERVICES=services,
        SERVICE_UPDATED_AT=updated_at,
        DIAGNOSE=str(stub_bin / "diagnose"),
        PATH=f"{stub_bin}:{env['PATH']}",
        BASH_ENV="",
    )
    return env


def run_gate(services: str, *tables: str, **stub) -> subprocess.CompletedProcess:
    """Poll the gate once, ``churning`` seconds into a non-converged deploy.

    Args:
        services: ``docker stack services`` table the stub returns.
        tables: ``service_ps`` then ``service_errors``, positionally.
        stub: any key of ``_BLANK_STUB``:
            service_ps: verbose ``docker service ps`` table for the report.
            service_errors: ``name|current state|error`` rows, newest first.
            service_inspect: ``name update-state`` rows for the latched check.
            service_running: ``service|current state`` rows carrying
                desired-state=running, one per task of the current spec.
            churning: seconds since the deploy bumped the service ``UpdatedAt``.
            updated_at: raw ``UpdatedAt`` epoch, overriding ``churning``.
            deploy_since: epoch seconds the deploy stamped before it ran.
            deployed_services: space-separated services the deploy reported
                creating or updating.
            inspect_startedat_fails: reject the StartedAt format, as an older
                docker would.
            service_inspect_plain: rows the fallback format returns.
            service_logs: output ``docker service logs`` returns.
            service_logs_fails: make ``docker service logs`` fail.
            task_containers: ``<service>.<slot>.<task id>`` rows, one per
                task container.
            journal: what ``journalctl`` prints for those containers.
    """
    unknown = set(stub) - set(_BLANK_STUB)
    if unknown:
        raise TypeError(f"unknown stub settings: {sorted(unknown)}")
    settings = {**_BLANK_STUB, **dict(zip(_TABLES, tables, strict=False)), **stub}
    with tempfile.TemporaryDirectory() as tmp:
        stub_bin = Path(tmp) / "bin"
        stub_bin.mkdir()
        _install_stubs(stub_bin)
        return subprocess.run(
            ["bash", str(GATE)],
            env=_stub_env(services, settings, stub_bin),
            capture_output=True,
            text=True,
            check=False,
        )
