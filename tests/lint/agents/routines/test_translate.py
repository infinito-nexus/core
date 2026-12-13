from __future__ import annotations

import ast
import unittest

from utils.cache.files import PROJECT_ROOT, read_text

_ROUTINE = PROJECT_ROOT / "agents" / "routines" / "translate.py"


def foreign_logic(source: str) -> list[str]:
    """Return what in a routine module goes beyond the contract: a function
    other than ``build`` or an import from outside ``agents.routines.contract``
    and ``__future__``.

    Args:
        source: the routine module's source.
    """
    found: list[str] = []
    for node in ast.parse(source).body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if node.name != "build":
                found.append(node.name)
        elif isinstance(node, ast.ImportFrom):
            if node.module not in ("__future__", "agents.routines.contract"):
                found.append(f"from {node.module}")
        elif isinstance(node, ast.Import):
            found.extend(f"import {alias.name}" for alias in node.names)
    return found


class TestTheRoutineHoldsNoCopyOfTheLogic(unittest.TestCase):
    def test_the_routine_holds_no_copy_of_the_logic(self) -> None:
        self.assertEqual(foreign_logic(read_text(str(_ROUTINE))), [])

    def test_a_copied_function_is_found(self) -> None:
        source = (
            "from __future__ import annotations\n"
            "from utils.i18n import catalogs\n"
            "def translate_catalog(path):\n    return path\n"
            "def build():\n    return None\n"
        )
        self.assertEqual(
            foreign_logic(source), ["from utils.i18n", "translate_catalog"]
        )


if __name__ == "__main__":
    unittest.main()
