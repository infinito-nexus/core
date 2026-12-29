#!/usr/bin/env python3
"""
Args:
    FAKE_WORLD: see ``_world.py``.
"""

import argparse
import sys

from _world import refuse, world


def main() -> int:
    parser = argparse.ArgumentParser(prog="apt-get")
    parser.add_argument("-q", action="store_true")
    parser.add_argument("-o", dest="option", required=True)
    parser.add_argument("command", choices=["check"])
    name, _, seconds = parser.parse_args().option.partition("=")
    if name != "DPkg::Lock::Timeout":
        return refuse(f"apt-get knows no option {name}", code=100)
    with world() as state:
        if state["lock"]["seconds"] > int(seconds):
            return refuse("Could not get lock /var/lib/dpkg/lock-frontend", code=100)
        state["lock"]["seconds"] = 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
