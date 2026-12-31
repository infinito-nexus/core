"""The programs a pod runs before its app starts."""

from __future__ import annotations

from typing import Any

from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.kubernetes.probe.pods import NOBODY
from utils.kubernetes.programs import body

PROGRAMS = PROJECT_ROOT / "roles/sys-svc-compose/files/shell/kubernetes"
LOOKS = 30


def step_program(name: str) -> str:
    """
    Args:
        name: the file of the program.

    Returns:
        What the step runs: the file from its first line that is no comment.
    """
    return body(read_text(str(PROGRAMS / name)))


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


def await_rules(image: str, calls_api: bool) -> dict[str, Any]:
    """
    Args:
        image: an image with a shell and ``nc``.
        calls_api: whether the rules let the pod call the API of the cluster.

    Returns:
        The step that ends once the network rules of the pod are in force. The
        network plugin writes them after the pod has its address, so an app that
        starts at once would reach what they close. The name service has to
        answer meanwhile, so a network that does not work yet is no proof.
    """
    return {
        "name": "await-rules",
        "image": image,
        "command": step_command(
            "await_rules.sh", str(LOOKS), "open" if calls_api else "closed"
        ),
        "resources": {
            "requests": {"cpu": "10m", "memory": "16Mi"},
            "limits": {"memory": "32Mi"},
        },
        "terminationMessagePolicy": "FallbackToLogsOnError",
        "securityContext": {
            "runAsUser": NOBODY,
            "runAsGroup": NOBODY,
            "runAsNonRoot": True,
            "allowPrivilegeEscalation": False,
            "readOnlyRootFilesystem": True,
            "capabilities": {"drop": ["ALL"]},
        },
    }
