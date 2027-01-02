#!/usr/bin/env python3
"""
Args:
    FAKE_HOST: folder with ``active`` (the units that run, one per line),
        ``clock`` (what timedatectl says), ``sent`` (what logger was given),
        ``processes`` (what the manager lists) and ``answer`` (what its indexer
        returns); ``asked`` keeps the query.
"""

import os
import sys
from pathlib import Path

HOST = Path(os.environ["FAKE_HOST"])


def _held(name):
    if not (HOST / name).exists():
        return ""
    with (HOST / name).open(encoding="utf-8") as file:
        return file.read()


def main():
    program, words = Path(sys.argv[0]).name, sys.argv[1:]
    if program == "logger":
        (HOST / "sent").write_text(sys.stdin.read(), encoding="utf-8")
    elif program == "timedatectl":
        print(_held("clock"))
    elif program == "systemctl":
        active = words[-1] in _held("active").split()
        print("active" if active else "inactive")
        return 0 if active else 3
    elif program == "manager":
        print(_held("processes"))
    else:
        (HOST / "asked").write_text(sys.stdin.read(), encoding="utf-8")
        print(_held("answer"), end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
