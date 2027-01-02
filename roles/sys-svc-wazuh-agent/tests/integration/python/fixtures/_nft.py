#!/usr/bin/env python3
"""
Args:
    FAKE_WORLD: see ``_world.py``.
"""

import re
import sys
from pathlib import Path

from _world import node, refuse, world

from tests.utils.nftables import sets_of

TABLE = re.compile(r"table inet (\w+) \{")
PORT = re.compile(r"tcp dport (\d+)")


def _elements(text):
    return [element.strip() for element in text.strip("{} ").split(",")]


def main() -> int:
    given = sys.argv[1:]
    with world() as state:
        if node() != state["manager"]["host"]:
            return refuse(f"no agent port is filtered on {node()}", code=1)
        if given[0] == "-c":
            return 0
        if given[0] == "-f":
            with Path(given[1]).open(encoding="utf-8") as ruleset:
                text = ruleset.read()
            held = {**sets_of(text), "ruleset": text}
            held |= {"table": TABLE.search(text)[1], "port": int(PORT.search(text)[1])}
            state["firewall"] = held
            state["calls"].append("nft -f")
        elif given[:3] == ["list", "table", "inet"]:
            if given[3] != state["firewall"]["table"]:
                return 1
            print(f"table inet {given[3]} {{ chain prerouting {{ }} }}")
        elif given[:3] == ["get", "element", "inet"]:
            if given[3] != state["firewall"]["table"]:
                return 1
            held = state["firewall"].get(given[4], [])
            return 0 if set(_elements(given[5])) <= set(held) else 1
        else:
            return refuse(f"nft knows no {given}", code=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
