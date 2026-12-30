#!/usr/bin/env python3
"""Run a command as an exec that drops the bytes an early end of the input overtakes.

Args:
    argv: the command and its arguments.
"""

from __future__ import annotations

import os
import select
import subprocess
import sys

QUIET_SECONDS = 0.5
BLOCK = 65536

command = subprocess.Popen(sys.argv[1:], stdin=subprocess.PIPE)
held = b""
while command.poll() is None:
    ready, _, _ = select.select([0], [], [], QUIET_SECONDS)
    block = os.read(0, BLOCK) if ready else b""
    if ready and not block:
        break
    held += block
    if held and not ready:
        command.stdin.write(held)
        command.stdin.flush()
        held = b""
command.stdin.close()
raise SystemExit(command.wait())
