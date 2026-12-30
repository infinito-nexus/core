"""Runs a playbook that knows few roles and hardly waits between two tries.

Args (env): ROLES is the folder with the roles the lookups may read.
"""

import os
import time
from pathlib import Path

from ansible.cli.playbook import main

import utils.cache

utils.cache.ROLES_DIR = Path(os.environ["ROLES"])
wait = time.sleep
time.sleep = lambda seconds: wait(min(seconds, 0.01))
main()
