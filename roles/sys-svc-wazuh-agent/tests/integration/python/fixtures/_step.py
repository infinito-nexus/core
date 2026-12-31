"""Write down whether the watcher takes the program that started this one for a step.

Usage::

    _step.py WATCH_PY ANSWERS
"""

import importlib.util
import os
import sys
from pathlib import Path

spec = importlib.util.spec_from_file_location("watch", sys.argv[1])
watch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(watch)
with Path(sys.argv[2]).open("a", encoding="utf-8") as answers:
    answers.write(f"{watch.is_step(Path('/proc', str(os.getppid())))}\n")
