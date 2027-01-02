"""Copy every line of the input into the journal of the test.

Args:
    argv: the file of the journal, the field that names the application and the
        application of the lines.
"""

import json
import sys
from pathlib import Path

path, field, application = sys.argv[1:]
with Path(path).open("a", encoding="utf-8", buffering=1) as journal:
    for line in iter(sys.stdin.readline, ""):
        entry = {field: application, "MESSAGE": line.rstrip("\n")}
        journal.write(json.dumps(entry) + "\n")
