"""Stand in for ``container exec``: run the command here, with only the variables ``-e`` names.

Args:
    GITEA_SOURCES: environment; state file of the stand-in for ``gitea`` beside this one.
"""

import os
import subprocess
import sys

arguments = sys.argv[2:]
environment = {name: os.environ[name] for name in ("PATH", "GITEA_SOURCES")}
while arguments[0].startswith("-"):
    option = arguments.pop(0)
    if option == "-i":
        continue
    value = arguments.pop(0)
    if option == "-e" and value in os.environ:
        environment[value] = os.environ[value]
command = arguments[1:]
if command[:2] == ["sh", "-lc"]:
    command[1] = "-c"
sys.exit(subprocess.run(command, env=environment, check=False).returncode)
