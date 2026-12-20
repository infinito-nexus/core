"""Recognise passledger's ``covers:`` directive.

A ``covers:`` line names the files a test file reads, so passledger runs
the test when one of them changes. Its values are repository paths and
may name the test file itself, a requirement document or any other file
the test reads; lints that forbid such paths in prose skip these lines.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterator

_DIRECTIVE = re.compile(r"^\s*(?:#|//|--|;|/?\*|\{#|<!--)\s*covers:\s*\S")


def is_covers_directive(line: str) -> bool:
    """Return whether *line* is a passledger ``covers:`` directive.

    Args:
        line: one line of a source file.
    """
    return _DIRECTIVE.match(line) is not None


def lines_without_covers(text: str) -> Iterator[tuple[int, str]]:
    """Yield the 1-based number and text of every line that is no directive.

    Args:
        text: the content of a source file.
    """
    for number, line in enumerate(text.splitlines(), start=1):
        if not is_covers_directive(line):
            yield number, line


def text_without_covers(text: str) -> str:
    """Return *text* without its ``covers:`` directive lines.

    Args:
        text: the content of a source file.
    """
    return "\n".join(line for _, line in lines_without_covers(text))
