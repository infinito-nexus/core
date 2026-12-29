"""
Exit codes:
    0: every volume and every database is in the new generation.
    1: something is missing, nothing was saved, or a saved app does not run
        again. The journal names it. The generations from before are untouched.
"""

from __future__ import annotations

import argparse
import os
import signal
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from utils.kubernetes.backup.cluster import Cluster
from utils.kubernetes.backup.errors import BackupError
from utils.kubernetes.backup.folders import named
from utils.kubernetes.backup.run import back_up, resume
from utils.kubernetes.backup.settings import load

if TYPE_CHECKING:
    from types import FrameType

ONLY_THE_OWNER = 0o077
TERMINATED = 128 + signal.SIGTERM


def end(_number: int, _frame: FrameType | None) -> None:
    raise SystemExit(TERMINATED)


def say(line: str) -> None:
    print(line, flush=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Save the volumes and databases of every app in the cluster."
    )
    parser.add_argument("settings", type=Path, help="the file the deploy wrote")
    parser.add_argument(
        "--resume",
        action="store_true",
        help="save nothing, only start what a killed run left stopped",
    )
    args = parser.parse_args(argv)
    os.umask(ONLY_THE_OWNER)
    signal.signal(signal.SIGTERM, end)
    settings = load(args.settings)
    cluster = Cluster(settings.kubectl, settings.answer_seconds, settings.copy_seconds)
    try:
        if args.resume:
            for app in resume(cluster, settings):
                say(f"started {app}, which a killed run had stopped")
            return 0
        finished = back_up(cluster, settings, say)
    except (OSError, BackupError) as exc:
        print(f"ERROR: {named(str(exc))}", file=sys.stderr)
        return 1
    say(f"OK: the cluster is saved in {finished}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
