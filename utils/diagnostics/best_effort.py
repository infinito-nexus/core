from __future__ import annotations

import os
import re
import subprocess
import sys
import time
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

EXEC_TIMEOUT = 120
JOURNAL_TIMEOUT = 600
DEADLINE_ENV = "RESCUE_DEADLINE"
SKIPPED = b"[skipped: past RESCUE_DEADLINE]\n"


def run(
    cmd: list[str], *, timeout: float = EXEC_TIMEOUT, stdin: bytes | None = None
) -> subprocess.CompletedProcess:
    """Best-effort subprocess wrapper: never raises, captures everything."""
    if os.environ.get(DEADLINE_ENV):
        timeout = min(timeout, float(os.environ[DEADLINE_ENV]) - time.time())
        if timeout <= 0:
            return subprocess.CompletedProcess(cmd, 124, b"", SKIPPED)
    try:
        return subprocess.run(
            cmd, input=stdin, capture_output=True, timeout=timeout, check=False
        )
    except (subprocess.TimeoutExpired, OSError) as exc:
        return subprocess.CompletedProcess(cmd, 124, b"", str(exc).encode())


def write(path: Path, data: bytes) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    except OSError as exc:
        print(f"rescue: cannot write {path}: {exc}", file=sys.stderr)


def capture(
    out: Path, name: str, cmd: list[str], *, timeout: int = EXEC_TIMEOUT
) -> None:
    result = run(cmd, timeout=timeout)
    record(out / name, result.stdout + result.stderr, result.returncode)


def record(path: Path, body: bytes, returncode: int) -> None:
    """Args:
    path: the snapshot file.
    body: the captured output.
    returncode: the exit status named in the file when ``body`` is blank.
    """
    if not body.strip():
        body = f"[no output, exit {returncode}]\n".encode()
    write(path, body)


def source_name(path: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", path.strip("/")) + ".txt"


def sanitize(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]", "_", name)


def list_lines(cmd: list[str]) -> list[str]:
    result = run(cmd)
    if result.returncode != 0:
        return []
    return [
        line
        for line in result.stdout.decode(errors="replace").splitlines()
        if line.strip()
    ]
