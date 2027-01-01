"""
Usage:
    _recover.py SETTINGS GENERATION ROLE

Env: STAND_IN_RESTORE
"""

import os
import shutil
import sys
from pathlib import Path

settings, generation, role = sys.argv[1:]
ending = os.environ["STAND_IN_RESTORE"]
if ending == "fails":
    raise SystemExit(f"ERROR: {role} is not restored")
if ending == "works":
    shutil.copy(Path(generation) / "marker", Path(settings).with_name("marker"))
