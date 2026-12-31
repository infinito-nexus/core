#!/usr/bin/env python3
"""A container engine and a journal beside this file.

``container events`` prints the lines of ``events`` that are newer than
``--since`` and ends, or stays silent when a file ``quiet`` exists,
``logger --journald`` adds each ``MESSAGE`` to ``journal``.
"""

import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).parent


def main():
    if Path(sys.argv[0]).name == "logger":
        for line in sys.stdin:
            name, _, value = line.partition("=")
            if name == "MESSAGE":
                with (HERE / "journal").open("a") as journal:
                    journal.write(value)
        return
    if sys.argv[1] != "events":
        print("[{}]" if sys.argv[1] == "inspect" else "", end="")
        return
    since = 0.0
    if "--since" in sys.argv:
        since = float(sys.argv[sys.argv.index("--since") + 1])
    with (HERE / "events").open() as events:
        for line in events:
            if json.loads(line)["timeNano"] / 10**9 >= since:
                print(line.rstrip(), flush=True)
    if (HERE / "quiet").exists():
        time.sleep(600)


main()
