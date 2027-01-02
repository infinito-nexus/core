#!/usr/bin/env python3
"""Run baudolo so that only the primary or writer of a database cluster dumps.

Usage:
    baudolo-ha-gate --config FILE --backups-dir DIR --repo-name NAME -- CMD...

Exit codes: baudolo's own code when it fails, 3 when an expected dump is
missing, 4 when a local instance could not be probed and everything else is
backed up, 64 on bad usage, 0 otherwise.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import shutil
import subprocess
import sys
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path

PRIMARY = "primary"
REPLICA = "replica"
UNKNOWN = "unknown"
ABSENT = "absent"
EXCLUDE_FLAG = "--volumes-no-backup-required"
MANIFEST_FILE = "manifest.json"
STAMP_FILE = "directory_stemp.json"
FILES_DIR = "files"
MISSING_DUMP = 3
USAGE = 64
TIMEOUT = 30
MACHINE_ID_FILE = Path("/etc/machine-id")

PROBE_FAILED = 4
PROBE_REPLICA_RC = 1
PROBE_ABSENT_RC = 3

Runner = Callable[[Sequence[str]], subprocess.CompletedProcess]


def report(message: str) -> None:
    print(f"baudolo-ha-gate: {message}", file=sys.stderr, flush=True)


def _run(argv: Sequence[str]) -> subprocess.CompletedProcess:
    return subprocess.run(
        list(argv), capture_output=True, text=True, check=False, timeout=TIMEOUT
    )


def probe_role(instance: dict, runner: Runner = _run) -> str:
    """Return PRIMARY, REPLICA, ABSENT or UNKNOWN for one local instance.

    ABSENT means the instance's service is not deployed yet, as while a
    standalone engine migrates to the HA form; its volume, if it exists on
    this host, still belongs to that standalone engine.

    Args:
        instance: ``{"service", "probe", ...}`` from the gate config, where
            ``probe`` is the argv of the engine's primary probe for it.
        runner: executes an argv and returns the completed process.
    """
    probe = instance.get("probe")
    if not isinstance(probe, list) or not probe:
        raise ValueError(f"no probe argv for {instance.get('service')!r}")
    service = instance.get("service")
    try:
        answer = runner(probe)
    except (OSError, subprocess.TimeoutExpired) as exc:
        report(f"the probe of {service} could not run: {type(exc).__name__}")
        return UNKNOWN
    if answer.returncode == 0:
        return PRIMARY
    if answer.returncode == PROBE_REPLICA_RC:
        return REPLICA
    if answer.returncode == PROBE_ABSENT_RC:
        return ABSENT
    report(f"the probe of {service} exited {answer.returncode}")
    return UNKNOWN


def plan(instances: Sequence[dict], roles: dict[str, str]) -> tuple[list, list]:
    """Split local instances into volumes to dump and volumes to skip.

    Args:
        instances: local instances from the gate config.
        roles: service name to PRIMARY/REPLICA/ABSENT/UNKNOWN.

    Returns:
        ``(dump_volumes, skip_volumes)``; a replica or unknown instance is
        skipped, because the primary elsewhere backs it up. A primary whose
        engine has no SQL dump (``sql: false``) is backed up but expects none.
        An absent instance is neither: the standalone engine that still owns
        its volume during a migration is backed up as in the standalone form.
    """
    dump, skip = [], []
    for instance in instances:
        role = roles.get(instance["service"])
        if role == ABSENT:
            continue
        if role != PRIMARY:
            skip.append(instance["volume"])
        elif instance.get("sql", True):
            dump.append(instance["volume"])
    return dump, skip


def with_excluded(argv: Sequence[str], volumes: Sequence[str]) -> list[str]:
    """Return ``argv`` with ``volumes`` merged into its exclusion flag.

    argparse keeps only the last occurrence of a flag, so a second
    ``--volumes-no-backup-required`` would drop the role's own exclusions.
    """
    argv = list(argv)
    if not volumes:
        return argv
    if EXCLUDE_FLAG not in argv:
        return [*argv, EXCLUDE_FLAG, *volumes]
    at = argv.index(EXCLUDE_FLAG) + 1
    end = at
    while end < len(argv) and not argv[end].startswith("-"):
        end += 1
    merged = list(dict.fromkeys(argv[at:end] + list(volumes)))
    return argv[:at] + merged + argv[end:]


def machine_hash(machine_id_file: Path) -> str:
    """Return the directory name baudolo files this machine's backups under.

    Args:
        machine_id_file: the host's machine-id file.
    """
    return hashlib.sha256(machine_id_file.read_bytes()).hexdigest()


def newest_generation(backups_dir: Path, machine: str, repo_name: str) -> Path | None:
    """Return the most recently written generation of this machine's ``repo_name``.

    Args:
        backups_dir: the backup root holding one directory per machine.
        machine: this machine's directory name, from ``machine_hash``.
        repo_name: the backup repository name.
    """
    generations = [
        path for path in (backups_dir / machine / repo_name).glob("*") if path.is_dir()
    ]
    return max(generations, key=lambda p: p.stat().st_mtime, default=None)


def missing_dumps(generation: Path | None, volumes: Sequence[str]) -> list[str]:
    """Return every expected volume the generation holds no SQL dump for.

    Args:
        generation: newest generation directory, or None when none exists.
        volumes: data volumes of local primaries.
    """
    if not volumes:
        return []
    if generation is None:
        return list(volumes)
    try:
        manifest = json.loads((generation / MANIFEST_FILE).read_text("utf-8"))
    except (OSError, json.JSONDecodeError):
        return list(volumes)
    state = manifest.get("volumes", {})
    return [v for v in volumes if not state.get(v, {}).get("dumped")]


@contextlib.contextmanager
def held(directory: Path) -> Iterator[Path | None]:
    """Hold a directory open so that nobody can swap it for a link meanwhile.

    Args:
        directory: an absolute path without links.

    Returns:
        A path to the open directory, or None when it is missing. Also None,
        and reported, when it cannot be opened or a link leads elsewhere.
    """
    try:
        handle = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    except FileNotFoundError:
        yield None
        return
    except OSError as exc:
        report(f"cannot open {directory}, deleted nothing in it: {exc.strerror}")
        yield None
        return
    try:
        opened = Path(f"/proc/self/fd/{handle}")
        if opened.readlink() == directory:
            yield opened
        else:
            report(f"a link leads from {directory} elsewhere, deleted nothing there")
            yield None
    finally:
        os.close(handle)


def purge_file_copies(generation: Path | None, volumes: Sequence[str]) -> None:
    """Remove the file-level fallback baudolo wrote for undumped volumes."""
    if generation is None:
        return
    try:
        manifest = json.loads((generation / MANIFEST_FILE).read_text("utf-8"))
    except (OSError, json.JSONDecodeError):
        files_dir = FILES_DIR
    else:
        files_dir = manifest.get("layout", {}).get("files_dir") or FILES_DIR
    if (
        not isinstance(files_dir, str)
        or Path(files_dir).name != files_dir
        or files_dir == ".."
    ):
        files_dir = FILES_DIR
    for volume in volumes:
        with held(generation / volume) as inside:
            if inside is not None:
                shutil.rmtree(inside / files_dir, ignore_errors=True)


def withdraw_stamp(generation: Path | None) -> None:
    """Remove the stamp that vouches for a generation which is not whole.

    Args:
        generation: newest generation directory, or None when none exists.
    """
    if generation is None:
        return
    with held(generation) as inside:
        if inside is not None:
            (inside / STAMP_FILE).unlink(missing_ok=True)


def every_dump_written(generation: Path | None, volumes: Sequence[str]) -> bool:
    """Check the dumps; a missing one costs its file copy and the stamp.

    Args:
        generation: newest generation directory, or None when none exists.
        volumes: data volumes of local primaries.

    Returns:
        Whether the generation holds an SQL dump of every volume.
    """
    missing = missing_dumps(generation, volumes)
    if not missing:
        return True
    purge_file_copies(generation, missing)
    withdraw_stamp(generation)
    report(
        "no SQL dump for primary volume(s) "
        + ", ".join(missing)
        + "; refusing the file copy. Check the consumer rows in databases.csv."
    )
    return False


def ask_all(
    instances: Sequence[dict], runner: Runner
) -> tuple[dict[str, str], list[str]]:
    """Ask every local instance for its role and report the answers.

    Args:
        instances: local instances from the gate config.
        runner: executes an argv and returns the completed process.

    Returns:
        The role by service name, and the services that could not be asked.
    """
    roles = {i["service"]: probe_role(i, runner) for i in instances}
    for service, role in sorted(roles.items()):
        report(f"{service} is {role}")
    unknown = sorted(s for s, role in roles.items() if role == UNKNOWN)
    if unknown:
        report(
            "cannot tell primary and replica apart for "
            + ", ".join(unknown)
            + "; backing up everything else, then failing."
        )
    return roles, unknown


def back_up(
    options: argparse.Namespace,
    command: Sequence[str],
    instances: Sequence[dict],
    runner: Runner,
) -> int:
    """Run the backup command for what this host has to back up.

    Args:
        options: the parsed options of the gate.
        command: the argv of the backup command.
        instances: local instances from the gate config.
        runner: executes the probe of an instance.

    Returns:
        The exit code of the gate.
    """
    roles, unknown = ask_all(instances, runner)
    dump, skip = plan(instances, roles)
    backups_dir = Path(options.backups_dir).resolve()
    machine = machine_hash(Path(options.machine_id_file))
    before = newest_generation(backups_dir, machine, options.repo_name)
    result = subprocess.run(with_excluded(command, skip), check=False)
    generation = newest_generation(backups_dir, machine, options.repo_name)
    if unknown and generation != before:
        withdraw_stamp(generation)
    if result.returncode != 0:
        report(f"the backup command exited {result.returncode}")
        return result.returncode
    if not every_dump_written(generation, dump):
        return MISSING_DUMP
    if unknown:
        report("this generation holds no backup of " + ", ".join(unknown))
        return PROBE_FAILED
    return 0


def main(argv: Sequence[str] | None = None, runner: Runner = _run) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if "--" not in args:
        report(
            "usage: baudolo-ha-gate --config F --backups-dir D --repo-name N -- CMD..."
        )
        return USAGE
    split = args.index("--")
    parser = argparse.ArgumentParser(prog="baudolo-ha-gate")
    parser.add_argument("--config", required=True)
    parser.add_argument("--backups-dir", required=True)
    parser.add_argument("--repo-name", required=True)
    parser.add_argument("--machine-id-file", default=str(MACHINE_ID_FILE))
    options = parser.parse_args(args[:split])
    command = args[split + 1 :]
    if not command:
        report("no command after --")
        return USAGE

    config_path = Path(options.config)
    instances = []
    if config_path.is_file():
        instances = json.loads(config_path.read_text("utf-8")).get("instances", [])
    return back_up(options, command, instances, runner)


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
