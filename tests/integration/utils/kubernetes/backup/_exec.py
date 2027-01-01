"""
Usage: _exec.py WAY FOLDER exec ARGUMENTS... -- PROGRAM...

Runs the program here, with the folder in the place of the one that keeps results in
a pod. The way says what the caller hears of a program that is given an input:

    told: how it ended
    lost: that the connection broke, once it has ended
    unnoticed: that all is well, while it still runs
    never: nothing, and the call does not end
    late: how it ended, but it begins a while after the call
    vanished: that all is well, while something ended it from outside

With ``silent`` nobody answers when the pod is asked for a result, with ``empty`` the
answer is empty, and with ``stuck`` the program runs for ever.
"""

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

from utils.kubernetes.backup.cluster import RESULTS
from utils.kubernetes.backup.programs import TELL_RESULT, program

way, folder, *given = sys.argv[1:]
command = [
    folder if part == RESULTS else part for part in given[given.index("--") + 1 :]
]
is_asked = program(TELL_RESULT) in command
if is_asked and way == "silent":
    sys.exit("Unable to connect to the server")
if is_asked and way == "empty":
    sys.exit()
if is_asked and way == "stuck":
    sys.exit(print("running"))
if is_asked:
    sys.exit(subprocess.run(command, check=False).returncode)
data = sys.stdin.buffer.read()
if way == "stuck":
    time.sleep(60)
if way == "late":
    time.sleep(1)
with subprocess.Popen(
    command,
    stdin=subprocess.PIPE,
    stdout=subprocess.DEVNULL,
    stderr=subprocess.DEVNULL,
    start_new_session=True,
) as call:
    if way == "unnoticed":
        sys.stdout.close()
    if way == "vanished":
        call.stdin.write(data[:1])
        call.stdin.flush()
        name = f"infinito-result-{command[command.index(folder) + 1]}"
        while not Path(folder, name, "printed").exists():
            time.sleep(0.05)
        os.killpg(call.pid, signal.SIGKILL)
        sys.exit()
    call.stdin.write(data)
    call.stdin.close()
    if way == "unnoticed":
        sys.exit()
    call.wait()
if way == "never":
    time.sleep(60)
if way == "lost":
    sys.exit("websocket: close 1006 (abnormal closure)")
