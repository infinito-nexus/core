#!/usr/bin/env python3
"""Pull the newest backup generations from a remote provider via rsync.

Every network operation is bounded (ssh ConnectTimeout/ServerAlive, rsync
--timeout): the systemd unit is Type=oneshot and would otherwise inherit the
24h default start timeout, so a stalled provider must fail fast instead of
eating the whole job budget.

The provider is not trusted: every name it answers with is matched against a
pattern before it becomes a path, and no command passes through a shell here.
"""

import argparse
import glob
import re
import shlex
import subprocess
import sys
import time
from pathlib import Path

SSH = (
    "ssh",
    "-o",
    "BatchMode=yes",
    "-o",
    "ConnectTimeout=30",
    "-o",
    "ServerAliveInterval=15",
    "-o",
    "ServerAliveCountMax=4",
)
MACHINE_ID = re.compile(r"[0-9a-f]{64}")
ENTRY_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
MAX_ATTEMPTS = 12
RETRY_DELAY_SECONDS = 300


def ask_provider(remote_host: str, command: str) -> str:
    """
    Args:
        remote_host: ``user@host`` of the provider.
        command: the command line, spelled exactly as the provider's
            forced-command wrapper whitelists it.

    Returns:
        The provider's stdout without surrounding whitespace.

    Raises:
        subprocess.CalledProcessError: the command exited non-zero.
    """
    try:
        result = subprocess.run(
            [*SSH, remote_host, command],
            capture_output=True,
            text=True,
            check=True,
        )
    except subprocess.CalledProcessError as error:
        print(f"Command failed (exit {error.returncode}): {command}", file=sys.stderr)
        print(error.stdout, error.stderr, sep="\n", file=sys.stderr)
        raise
    return result.stdout.strip()


def checked(pattern: re.Pattern[str], answer: str, meaning: str) -> str:
    """
    Args:
        pattern: what the whole answer has to match.
        answer: text the provider sent.
        meaning: what the answer stands for, named in the error.

    Returns:
        The unchanged answer.

    Raises:
        RuntimeError: the answer does not match.
    """
    if not pattern.fullmatch(answer):
        raise RuntimeError(f"the provider sent an invalid {meaning}: {answer!r}")
    return answer


def newest_remote_version(remote_host: str, type_dir: str) -> str:
    """
    Args:
        remote_host: ``user@host`` of the provider.
        type_dir: directory of one backup type, with a trailing slash.

    Returns:
        The name of the provider's newest version directory.

    Raises:
        RuntimeError: there is no version, or its path lies outside type_dir.
    """
    versions = ask_provider(remote_host, f"ls -d {type_dir}*").splitlines()
    print(f"remote backup versions:   {len(versions)}")
    if not versions:
        raise RuntimeError(f"No remote backups found for {remote_host}:{type_dir}")
    if not versions[-1].startswith(type_dir):
        raise RuntimeError(f"the provider left {type_dir}: {versions[-1]!r}")
    return checked(ENTRY_NAME, versions[-1].removeprefix(type_dir), "version name")


def rsync_with_retries(command: list[str]) -> None:
    """
    Args:
        command: the rsync argument list, repeated unchanged on every attempt.

    Raises:
        RuntimeError: the last attempt failed as well.
    """
    print(f"executing:                {shlex.join(command)}")
    exit_code = 0
    for attempt in range(1, MAX_ATTEMPTS + 1):
        exit_code = subprocess.run(command, check=False).returncode
        if exit_code == 0:
            return
        print(
            f"rsync exit {exit_code} on attempt {attempt}/{MAX_ATTEMPTS}",
            file=sys.stderr,
        )
        if attempt < MAX_ATTEMPTS:
            time.sleep(RETRY_DELAY_SECONDS)
    raise RuntimeError(f"rsync exit {exit_code} after {MAX_ATTEMPTS} attempts")


def pull_type(remote_host: str, type_dir: str) -> None:
    """
    Args:
        remote_host: ``user@host`` of the provider.
        type_dir: directory of one backup type, the same path on both sides,
            with a trailing slash.
    """
    previous = max(glob.glob("*", root_dir=type_dir), default="")
    print(f"last local backup:        {previous}")

    newest = newest_remote_version(remote_host, type_dir)
    print(f"last remote backup:       {newest}")

    destination = f"{type_dir}{newest}"
    Path(destination).mkdir(parents=True, exist_ok=True)

    rsync_with_retries(
        [
            "rsync",
            "-aHAX",
            "--partial",
            "--info=stats2",
            "--numeric-ids",
            "--delete",
            "--delete-excluded",
            "--timeout=300",
            "-e",
            shlex.join(SSH),
            "--rsync-path=sudo rsync",
            *([f"--link-dest={type_dir}{previous}"] if previous else []),
            f"{remote_host}:{destination}/",
            destination,
        ]
    )


def pull_backups(hostname: str, backups_dir: str) -> None:
    """
    Args:
        hostname: the provider to pull from.
        backups_dir: backup root, the same path on both sides.
    """
    remote_host = f"backup@{hostname}"
    print(f"pulling backups from:     {remote_host}")

    machine_id = checked(
        MACHINE_ID,
        ask_provider(remote_host, "sha256sum /etc/machine-id")[:64],
        "machine id",
    )
    machine_dir = f"{backups_dir.rstrip('/')}/{machine_id}/"
    print(f"backup dir:               {machine_dir}")

    names = ask_provider(
        remote_host,
        f"find {machine_dir} -maxdepth 1 -type d -execdir basename {{}} ;",
    ).splitlines()
    for name in names:
        if name == machine_id:
            continue
        backup_type = checked(ENTRY_NAME, name, "backup type")
        print(f"backup type:              {backup_type}")
        pull_type(remote_host, f"{machine_dir}{backup_type}/")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Pull backups from a remote backup host via rsync."
    )
    parser.add_argument(
        "hostname",
        help="Hostname from which backup should be pulled",
    )
    parser.add_argument(
        "--folder",
        required=True,
        help="Remote and local backup root directory",
    )
    args = parser.parse_args()

    try:
        pull_backups(args.hostname, args.folder)
        sys.exit(0)
    except Exception as e:
        print(
            f"Backup pull failed for host '{args.hostname}': {e}",
            file=sys.stderr,
        )
        sys.exit(1)


if __name__ == "__main__":
    main()
