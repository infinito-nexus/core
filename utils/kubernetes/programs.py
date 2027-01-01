from __future__ import annotations

from itertools import dropwhile


def body(text: str) -> str:
    """
    Args:
        text: the file of a program.

    Returns:
        The program from its first line that is no comment.
    """
    lines = text.splitlines(keepends=True)
    return "".join(dropwhile(lambda line: line.startswith("#"), lines))
