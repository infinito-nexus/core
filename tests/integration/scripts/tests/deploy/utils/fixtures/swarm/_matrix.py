"""Stand-in for the round loop of a baseline's swarm bench.

Args:
    argv[1]: name of the step that fails, empty for none.
"""

from __future__ import annotations

import sys


def step(name: str) -> int:
    print(name)
    return int(name == sys.argv[1])


def main() -> int:
    for round_index in range(2):
        drills = round_index == 0
        rc = step(f"deploy {round_index}")
        if rc == 0 and drills:
            rc = step(f"drill {round_index}")
        if rc == 0:
            rc = step(f"update {round_index}")
        if rc != 0:
            return rc
    return rc


if __name__ == "__main__":
    sys.exit(main())
