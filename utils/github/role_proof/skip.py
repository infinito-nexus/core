from __future__ import annotations

import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path

SKIP = "SKIP"
_CUT = "..."
_WORDS = 24
_WORD_LENGTH = 24
_WRAPPERS = '"`*[]{}<>'
_MARK = re.compile(r"^\W*(?:OK/)?SKIP(?:PED)?\b[\]:|\s]*")
_PROSE = re.compile(
    r"\(?(?:[A-Za-z]{1,16}|[0-9]{1,4})"
    r"(?:[-_/'](?:[A-Za-z]{1,16}|[0-9]{1,2}))*[).,:;]*"
)
_PART = re.compile(r"[A-Za-z]+|[0-9]+")


def skip_line(line: str) -> str | None:
    """Drop every word of a SKIP line that is no plain word, such as a key or an address.

    Args:
        line: a line as the test printed it, or as this function returned it.

    Returns:
        the line in one spelling and in plain words; None when the test did not
        mark it as skipped.
    """
    mark = _MARK.match(line)
    if mark is None:
        return None
    words = [word.strip(_WRAPPERS) for word in line[mark.end() :].split()]
    kept = [
        word if _plain(word) else _CUT
        for word in words
        if word == _CUT or any(character.isalnum() for character in word)
    ]
    return " ".join([SKIP, *kept[:_WORDS]])


def known_parts(folders: Iterable[Path]) -> frozenset[str]:
    """
    Args:
        folders: the source of everything the test can print on its own.

    Returns:
        every run of letters or digits the files below the folders hold.
    """
    parts = {SKIP}
    for folder in folders:
        for path in folder.rglob("*"):
            if path.is_file():
                text = path.read_text(
                    encoding="utf-8", errors="replace"
                )  # nocheck: cache-read  a role can hold a binary file
                parts.update(_PART.findall(text))
    return frozenset(parts)


def public_line(line: str, known: frozenset[str]) -> str:
    """Drop every word only the running system can have put into a SKIP line.

    Args:
        line: a line as ``skip_line`` returned it.
        known: what ``known_parts`` found in the source of the test.
    """
    return " ".join(
        word if known.issuperset(_PART.findall(word)) else _CUT
        for word in line.split(" ")
    )


def _plain(word: str) -> bool:
    return len(word) <= _WORD_LENGTH and bool(_PROSE.fullmatch(word))
