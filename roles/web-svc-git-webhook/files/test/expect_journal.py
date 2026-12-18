"""Wait until journald holds a JSON line for every expected record.

Fails as soon as a secret or payload text shows up under the tag.

Args:
    argv[1]: the journald tag.
    argv[2]: the Unix time to read from.
    argv[3]: seconds to wait.
    argv[4]: JSON list of records, each a subset of the fields one logged line must carry.

Environment:
    WEBHOOK_SECRET, STUB_SECRET: secrets that must never reach journald.
    SLEEP_SECONDS: seconds between two reads.

Exit codes:
    0: every record was found; one PASS line per record.
    1: a record is missing at the deadline, or a secret leaked.
"""

import json
import os
import subprocess
import sys
import time

tag, since, timeout, expected = (
    sys.argv[1],
    sys.argv[2],
    int(sys.argv[3]),
    json.loads(sys.argv[4]),
)
forbidden = [
    os.environ["WEBHOOK_SECRET"],
    os.environ["STUB_SECRET"],
    "sha256=",
    "Keep it logically awesome",
]


def read():
    out = subprocess.run(
        [
            "journalctl",
            "--no-pager",
            "--output=cat",
            f"--identifier={tag}",
            f"--since=@{since}",
        ],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    records = []
    for line in out.splitlines():
        if line.startswith("{"):
            try:
                records.append(json.loads(line))
            except ValueError:
                continue
    return records, [text for text in forbidden if text in out]


deadline = time.time() + timeout
while True:
    records, leaked = read()
    if leaked:
        sys.exit(f"secret or payload text reached journald under {tag}")
    missing = [
        want
        for want in expected
        if not any(all(got.get(k) == v for k, v in want.items()) for got in records)
    ]
    if not missing:
        break
    if time.time() > deadline:
        sys.exit(f"no journald line under {tag} for: {missing}")
    time.sleep(int(os.environ["SLEEP_SECONDS"]))
for want in expected:
    print(f"PASS: journald {tag}: {' '.join(f'{k}={v}' for k, v in want.items())}")
