"""
Args:
    argv[1:]: the files, each one JSON object per line.

Outputs:
    stdout: the JSON lines of every file as one JSON list.
"""

import json
import sys
from pathlib import Path

records = []
for path in sys.argv[1:]:
    with Path(path).open(encoding="utf-8") as handle:
        records += [json.loads(line) for line in handle]
print(json.dumps(records))
