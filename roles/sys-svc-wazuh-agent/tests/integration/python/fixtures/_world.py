"""
Args:
    FAKE_WORLD: JSON file, what the hosts of a test and their manager hold.
"""

import json
import os
import sys
from contextlib import contextmanager
from pathlib import Path


@contextmanager
def world():
    """
    Returns:
        The state, written back once the block ends without an error.
    """
    store = Path(os.environ["FAKE_WORLD"])
    with store.open(encoding="utf-8") as file:
        state = json.load(file)
    yield state
    store.write_text(json.dumps(state))


def node():
    """
    Returns:
        The host whose folder the running program was started from.
    """
    return Path(sys.argv[0]).parent.name


def refuse(reason, code):
    print(reason, file=sys.stderr)
    return code
