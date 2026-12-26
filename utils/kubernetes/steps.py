"""The programs a pod runs before its app starts."""

from __future__ import annotations

from itertools import dropwhile
from typing import Any

from utils import PROJECT_ROOT
from utils.cache.files import read_text

PROGRAMS = PROJECT_ROOT / "roles/sys-svc-compose/files/shell/kubernetes"
LOOKS = 30
_NOBODY = 65534


def step_program(name: str) -> str:
    """
    Args:
        name: the file of the program.

    Returns:
        What the step runs: the file from its first line that is no comment.
    """
    lines = read_text(str(PROGRAMS / name)).splitlines(keepends=True)
    return "".join(dropwhile(lambda line: line.startswith("#"), lines))


def step_command(name: str, *arguments: str) -> list[str]:
    """
    Args:
        name: the file of the program.
        arguments: what it is given.

    Returns:
        The command of the step. Kubernetes replaces ``$(NAME)`` in a command, so
        the program is escaped.
    """
    return ["sh", "-c", step_program(name).replace("$(", "$$("), "sh", *arguments]


def await_rules(image: str) -> dict[str, Any]:
    """
    Args:
        image: an image with a shell and ``nc``.

    Returns:
        The step that ends once the network rules of the pod are in force. The
        network plugin writes them after the pod has its address, so an app that
        starts at once would reach what they close. The name service has to
        answer meanwhile, so a network that does not work yet is no proof.
    """
    return {
        "name": "await-rules",
        "image": image,
        "command": step_command("await_rules.sh", str(LOOKS)),
        "resources": {
            "requests": {"cpu": "10m", "memory": "16Mi"},
            "limits": {"memory": "32Mi"},
        },
        "terminationMessagePolicy": "FallbackToLogsOnError",
        "securityContext": {
            "runAsUser": _NOBODY,
            "runAsGroup": _NOBODY,
            "runAsNonRoot": True,
            "allowPrivilegeEscalation": False,
            "readOnlyRootFilesystem": True,
            "capabilities": {"drop": ["ALL"]},
        },
    }
