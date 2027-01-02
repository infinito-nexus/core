#!/usr/bin/env python3
"""
Args:
    FAKE_ANSWERS: JSON file with one ``[exit code, stdout, stderr]`` per call;
        the last one stays.
    FAKE_GIVEN: file that keeps the command and the input of the last call.
"""

import json
import os
import sys
from pathlib import Path


def main():
    path = Path(os.environ["FAKE_ANSWERS"])
    with path.open(encoding="utf-8") as file:
        answers = json.load(file)
    code, said, complained = answers[0]
    if len(answers) > 1:
        path.write_text(json.dumps(answers[1:]), encoding="utf-8")
    given = {"command": sys.argv[1:], "input": sys.stdin.read()}
    Path(os.environ["FAKE_GIVEN"]).write_text(json.dumps(given), encoding="utf-8")
    print(said)
    print(complained, file=sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(main())
