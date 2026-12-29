from __future__ import annotations

from utils import PROJECT_ROOT
from utils.kubernetes.programs import body

PROGRAMS = PROJECT_ROOT / "roles/svc-bkp-kubernetes-2-local/files/shell/pod"


def program(name: str) -> str:
    """
    Args:
        name: the file of the program.

    Returns:
        What the pod runs.
    """
    path = PROGRAMS / name
    text = path.read_text(
        encoding="utf-8"
    )  # nocheck: cache-read - ships without utils.cache
    return body(text)
