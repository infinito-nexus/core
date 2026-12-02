"""Run a command pinned to the first N CPUs this process may use.

Args:
    argv[1]: CPU count N (INFINITO_WORKER_CPU); more than allowed keeps all.
    argv[2:]: the command, exec'd in place so its exit status is the caller's.
"""

import os
import sys

count, command = int(sys.argv[1]), sys.argv[2:]
os.sched_setaffinity(0, sorted(os.sched_getaffinity(0))[:count])
os.execvp(command[0], command)  # noqa: S606 - argv comes from run.sh, not from input
