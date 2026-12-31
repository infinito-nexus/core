"""The machine translations of a catalog, read without building the catalog."""

from __future__ import annotations

import re
from io import BytesIO
from typing import TYPE_CHECKING, Any

from babel.messages.pofile import read_po, unescape

from utils.i18n.catalog import MACHINE_PREFIX, is_machine_translation, read_catalog

if TYPE_CHECKING:
    from pathlib import Path

_TEXT = r'("[^\n]*"\n(?:"[^\n]*"\n)*)'
_ENTRY = re.compile(
    r"((?:\#(?![~-])[^\n]*\n)*)"
    rf"(?:msgctxt[ ]{_TEXT})?"
    rf"msgid[ ]{_TEXT}"
    rf"msgstr[ ]{_TEXT}"
    r"\n*",
    re.VERBOSE,
)
_MARKED = re.compile(rf"^\#\s*{re.escape(MACHINE_PREFIX)}", re.MULTILINE)
_CHARSET = "utf-8"

Entry = tuple[Any, Any, Any]


def _text(lines: str) -> str:
    """
    Args:
        lines: the quoted lines of one ``msgctxt``, ``msgid`` or ``msgstr``.
    """
    return "".join(map(unescape, lines[:-1].split("\n")))


def _canonical_entries(text: str) -> list[Entry] | None:
    """
    Args:
        text: a whole ``.po`` file.

    Returns:
        ``(context, id, string)`` of the marked entries, ``None`` when the text
        is not a UTF-8 header followed by unique singular entries.
    """
    header = _ENTRY.match(text)
    if header is None or header[2] is not None or _text(header[3]):
        return None
    entries: list[Entry] = []
    seen: set[tuple[str | None, str]] = set()
    end = header.end()
    while end < len(text):
        found = _ENTRY.match(text, end)
        if found is None:
            return None
        end = found.end()
        comments, context, message, string = found.groups()
        key = (None if context is None else _text(context), _text(message))
        if not key[1] or key in seen:
            return None
        seen.add(key)
        if MACHINE_PREFIX in comments and _MARKED.search(comments):
            entries.append((*key, _text(string)))
    if read_po(BytesIO(header[0].encode())).charset != _CHARSET:
        return None
    return entries


def machine_translations(path: Path) -> list[Entry]:
    """
    Args:
        path: a ``.po`` file.

    Returns:
        ``(context, id, string)`` of every entry a machine-translation mark
        stands on, in file order, as ``read_catalog`` returns them.
    """
    with path.open("rb") as handle:
        content = handle.read()
    try:
        entries = _canonical_entries(content.decode("utf-8"))
    except UnicodeDecodeError:
        entries = None
    if entries is not None:
        return entries
    return [
        (message.context, message.id, message.string)
        for message in read_catalog(path)
        if message.id
        and any(is_machine_translation(c) for c in message.user_comments or [])
    ]
