"""Lint: a client renders the bearer derived for itself, never a provider's base.

Two shapes are refused in every role's templates, tasks, handlers, vars,
defaults, meta and files, and in the top-level ``tasks``, ``templates``,
``playbooks``, ``group_vars``, ``host_vars`` and ``inventories``:

* ``lookup('mcp_client_bearer', <provider>)`` with no consumer term.
* A lookup that reads an adapter provider's declared bearer key outside that
  provider's own role, e.g. ``lookup('config', 'web-app-gitea',
  'secrets.credentials.mcp_bearer')``, also when another term is a nested
  lookup.

A call spread over several lines is read as one.
"""

from __future__ import annotations

import unittest
from collections.abc import Iterator, Mapping
from pathlib import Path

from utils.cache.files import iter_project_files, read_text
from utils.roles.applications.mcp_bearer import adapter_providers

from . import PROJECT_ROOT

_CALL = "lookup("
_SUFFIXES = frozenset({".j2", ".yml", ".yaml"})
_ROLE_DIRS = frozenset(
    {"templates", "tasks", "handlers", "vars", "defaults", "meta", "files"}
)
_TOP_DIRS = frozenset(
    {"tasks", "templates", "playbooks", "group_vars", "host_vars", "inventories"}
)


def _adapter_bearers() -> dict[str, str]:
    """Return each adapter-fronted provider's role name and declared bearer key."""
    bearers: dict[str, str] = {}
    for role, mcp in adapter_providers().items():
        credential = mcp.get("credential")
        key = credential.get("key") if isinstance(credential, Mapping) else None
        if key:
            bearers[role] = str(key)
    return bearers


def _scanned_files() -> list[Path]:
    """Return every file a client bearer can be rendered in."""
    files: list[Path] = []
    for path_str in iter_project_files(extensions=_SUFFIXES):
        path = Path(path_str)
        parts = path.relative_to(PROJECT_ROOT).parts
        if parts[0] in _TOP_DIRS or (
            parts[0] == "roles" and len(parts) > 3 and parts[2] in _ROLE_DIRS
        ):
            files.append(path)
    return sorted(files)


def _lookups(text: str) -> Iterator[tuple[int, int, list[str]]]:
    """Yield ``(start, end, terms)`` of every ``lookup(...)`` call in ``text``.

    Args:
        text: a whole file, so a call spanning lines is read as one.
    """
    start = text.find(_CALL)
    while start != -1:
        depth, quote, term, terms = 1, "", "", []
        index = start + len(_CALL)
        while index < len(text) and depth:
            char = text[index]
            if quote:
                quote = "" if char == quote else quote
            elif char in "'\"":
                quote = char
            elif char in "([{":
                depth += 1
            elif char in ")]}":
                depth -= 1
            if depth == 1 and not quote and char == ",":
                terms.append(term.strip())
                term = ""
            elif depth:
                term += char
            index += 1
        terms.append(term.strip())
        yield start, index, terms
        start = text.find(_CALL, start + len(_CALL))


def _outside_nested(call: str) -> str:
    """Return ``call`` with every nested ``lookup(...)`` cut out.

    Args:
        call: the joined terms of one lookup.
    """
    kept, cursor = [], 0
    for start, end, _terms in _lookups(call):
        if start >= cursor:
            kept.append(call[cursor:start])
            cursor = end
    kept.append(call[cursor:])
    return "".join(kept)


def _offenders(files: list[Path], bearers: dict[str, str]) -> list[str]:
    """Return one message per lookup that renders a bearer no client may hold.

    Args:
        files: the scanned files.
        bearers: adapter provider role name to its declared bearer key.
    """
    offenders: list[str] = []
    for path in files:
        relative = path.relative_to(PROJECT_ROOT)
        role = relative.parts[1] if relative.parts[0] == "roles" else ""
        text = read_text(str(path))
        for offset, _end, terms in _lookups(text):
            where = f"{relative}:{text.count(chr(10), 0, offset) + 1}"
            own = _outside_nested(", ".join(terms))
            if terms[0].strip("'\"") == "mcp_client_bearer" and (
                len(terms) < 3 or not all(terms)
            ):
                offenders.append(
                    f"{where}: lookup('mcp_client_bearer') names no consumer, so "
                    f"the client is handed no bearer of its own"
                )
            for provider, key in bearers.items():
                if provider != role and provider in own and f"credentials.{key}" in own:
                    offenders.append(
                        f"{where}: renders {provider}'s base {key}, which its "
                        f"adapter refuses from every client"
                    )
    return offenders


class TestMcpClientBearerDerived(unittest.TestCase):
    def test_no_client_renders_a_base_or_consumerless_bearer(self) -> None:
        offenders = _offenders(_scanned_files(), _adapter_bearers())
        self.assertEqual(
            [],
            offenders,
            f"client(s) rendering an MCP bearer the adapter refuses "
            f"({len(offenders)}):\n" + "\n".join(f"  - {o}" for o in offenders),
        )


if __name__ == "__main__":
    unittest.main()
