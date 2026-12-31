#!/usr/bin/env python3
"""Container CLI of test_upload_accounts_deploy: records its call and answers for the program.

Files beside it:
    call.json: written, ``argv`` and ``stdin`` of the call.
    answer.json: read, the outcome to print; without it the named program runs for real.
"""

import json
import subprocess
import sys
from pathlib import Path

PROGRAM = "node"

call = Path(__file__).with_name("call.json")
answer = Path(__file__).with_name("answer.json")
stdin = sys.stdin.read()
call.write_text(json.dumps({"argv": sys.argv, "stdin": stdin}))
if not answer.is_file():
    command = sys.argv[sys.argv.index(PROGRAM) :]
    sys.exit(subprocess.run(command, input=stdin, text=True, check=False).returncode)
printed = answer.read_text()  # nocheck: cache-read
sys.stdout.write(printed)
sys.exit(1 if json.loads(printed)["problems"] else 0)
