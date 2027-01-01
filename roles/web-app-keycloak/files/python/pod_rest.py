"""Run one of the REST scripts beside this module with the admin of a Keycloak pod.

Args:
    1: the script to run; it reads the stdin of this program.

Environment:
    KC_PODS: ``<role>/<service>`` of Keycloak, as ``container exec`` takes it.
    KC_PID: ``self``, which makes the script read its own environment.
"""

from __future__ import annotations

import os
import subprocess
import sys

from keycloak_admin import ADMIN_ENV_KEYS


def pod_environment(pods: str) -> dict[str, str]:
    """
    Args:
        pods: ``<role>/<service>`` of Keycloak.

    Returns:
        The user and the password of the permanent admin by the names the
        container knows them under.
    """
    found = subprocess.run(
        ["container", "exec", pods, "printenv", *ADMIN_ENV_KEYS],
        stdout=subprocess.PIPE,
        check=True,
        text=True,
    )
    return dict(zip(ADMIN_ENV_KEYS, found.stdout.splitlines(), strict=True))


if __name__ == "__main__":
    credentials = pod_environment(os.environ["KC_PODS"])
    command = [sys.executable, sys.argv[1]]
    os.execve(command[0], command, {**os.environ, **credentials})  # noqa: S606 - the script comes from the role
