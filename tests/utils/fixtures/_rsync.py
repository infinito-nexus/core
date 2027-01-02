#!/usr/bin/env python3
"""A stand-in for rsync that copies folders of this machine and can be cut off.

Environment:
    STANDIN_RSYNC_ENDS: file with the exit code of every coming call, one a
        line; a call beyond the last line ends with 0. A call that does not end
        with 0 has copied only what lies beside the folders, which rsync sends
        first.
    STANDIN_RSYNC_HOSTS: folder that stands for the file system of every host.
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
from fnmatch import fnmatch
from pathlib import Path


class Filter(argparse.Action):
    def __call__(self, parser, namespace, values, option_string=None):
        namespace.filters.append((option_string == "--include", values))


def chosen(name: str, filters: list[tuple[bool, str]]) -> bool:
    for wanted, pattern in filters:
        if fnmatch(name, pattern.removeprefix("/")):
            return wanted
    return True


def next_end(ends: Path) -> int:
    with ends.open("r+") as plan:
        first, _, rest = plan.read().partition("\n")
        plan.seek(0)
        plan.write(rest)
        plan.truncate()
    return int(first or 0)


def main() -> int:
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("--include", action=Filter)
    parser.add_argument("--exclude", action=Filter)
    parser.add_argument("--link-dest")
    parser.add_argument("--delete", action="store_true")
    parser.add_argument("--delete-excluded", action="store_true")
    parser.add_argument("-e")
    parser.add_argument("--rsync-path")
    parser.add_argument("source")
    parser.add_argument("destination")
    parser.set_defaults(filters=[])
    args, _ = parser.parse_known_args()

    host, remote, path = args.source.partition(":")
    source = Path(os.environ["STANDIN_RSYNC_HOSTS"] + path if remote else host)
    destination = Path(args.destination)
    end = next_end(Path(os.environ["STANDIN_RSYNC_ENDS"]))

    sent = {
        entry.name: entry
        for entry in source.iterdir()
        if chosen(entry.name, args.filters)
    }
    if args.delete:
        for entry in destination.iterdir():
            kept = entry.name in sent or not (
                args.delete_excluded or chosen(entry.name, args.filters)
            )
            if not kept:
                entry.unlink()
    for entry in sent.values():
        if entry.is_file():
            shutil.copy2(entry, destination / entry.name)
        elif end == 0:
            shutil.copytree(entry, destination / entry.name, dirs_exist_ok=True)
    return end


if __name__ == "__main__":
    sys.exit(main())
