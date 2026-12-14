"""Print the JSON lines of several files as one JSON list.

Args:
    argv[1:]: the files, each one JSON object per line.
"""

import json
import sys
from pathlib import Path

records = []
for path in sys.argv[1:]:
    with Path(path).open(encoding="utf-8") as handle:
        records += [json.loads(line) for line in handle]
print(json.dumps(records))
