from __future__ import annotations

from typing import TYPE_CHECKING

from utils import PROJECT_ROOT
from utils.kubernetes.programs import body

if TYPE_CHECKING:
    from pathlib import Path

FILES = PROJECT_ROOT / "roles/svc-bkp-kubernetes-2-local/files"
PROGRAMS = FILES / "shell/pod"
STATEMENTS = FILES / "sql"
KEEP_RESULT = "keep_result.sh"
TELL_RESULT = "tell_result.sh"
WHILE_AWAITED = "while_awaited.sh"


def program(name: str) -> str:
    """
    Args:
        name: the file of the program.

    Returns:
        What the pod runs.
    """
    return body(_text(PROGRAMS / name))


def statement(engine: str, name: str) -> str:
    """
    Args:
        engine: ``postgres`` or ``mariadb``.
        name: the file of statements for it.

    Returns:
        The statements.
    """
    return _text(STATEMENTS / engine / name)


def _text(path: Path) -> str:
    return path.read_text(
        encoding="utf-8"
    )  # nocheck: cache-read - ships without utils.cache
