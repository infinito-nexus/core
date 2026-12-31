#!/usr/bin/env python3
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

SLOW, LAST = 3, 6
folder = Path(os.environ["STORE"])
calls = folder / "calls"
with calls.open("a", encoding="utf-8") as tally:
    tally.write(".")
number = calls.stat().st_size
sys.stdin.read()
if number == SLOW:
    time.sleep(1)
if number == LAST:
    (folder / "next").touch()
