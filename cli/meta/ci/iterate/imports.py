"""Which modules a Python file imports, read from its syntax tree."""

from __future__ import annotations

import ast
import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterator

MODULE_UTILS = "ansible.module_utils."
STATEMENT_LISTS = ("body", "orelse", "finalbody", "handlers", "cases")
RELATIVE_IMPORT = re.compile(r"\bfrom[\s\\]*\.")


def _statements(tree: ast.AST) -> Iterator[ast.AST]:
    """
    Args:
        tree: a parsed module.

    Returns:
        every statement of the module, nested ones included. An import is a
        statement, so no expression has to be walked to find one.
    """
    pending = [tree]
    while pending:
        node = pending.pop()
        yield node
        for name in STATEMENT_LISTS:
            pending.extend(getattr(node, name, ()))


def imported(text: str, package: str) -> set[str]:
    """
    Args:
        text: a Python source; one that does not parse raises ``SyntaxError``.
        package: the dotted package its relative imports start from.

    Returns:
        every dotted name an import of the source may load, a module_utils
        name as its ``utils`` original.
    """
    targets: set[str] = set()
    for node in _statements(ast.parse(text)):
        if isinstance(node, ast.Import):
            targets.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                anchor = package.split(".")[: len(package.split(".")) - node.level + 1]
                base = ".".join([*anchor, base] if base else anchor)
            targets.add(base)
            targets.update(f"{base}.{alias.name}" for alias in node.names)
    return {
        "utils." + target[len(MODULE_UTILS) :]
        if target.startswith(MODULE_UTILS)
        else target
        for target in targets
        if target
    }
