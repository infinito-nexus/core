from __future__ import annotations

import os


def without_login() -> dict[str, str]:
    """
    Returns:
        The variables of this shell without its login at OpenBao, so that a
        command under test finds only the login the test gives it.
    """
    return {key: value for key, value in os.environ.items() if key != "BAO_TOKEN"}
