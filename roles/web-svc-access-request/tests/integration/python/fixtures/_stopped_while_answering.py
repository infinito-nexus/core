from __future__ import annotations

import os
import signal
from unittest import mock

from access_request import __main__ as entry


def application(_environ: dict, start_response) -> list[bytes]:
    """
    Args:
        start_response: takes the status and the headers.

    Returns:
        The body of the answer.
    """
    os.kill(os.getpid(), signal.SIGTERM)
    start_response("200 OK", [("Content-Type", "text/plain")])
    return [b"answered"]


if __name__ == "__main__":
    with mock.patch.object(entry, "from_environment", return_value=application):
        entry.main()
