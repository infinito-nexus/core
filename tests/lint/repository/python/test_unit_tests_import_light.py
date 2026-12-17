from __future__ import annotations

import ast
import tempfile
import unittest
from pathlib import Path
from typing import TYPE_CHECKING, ClassVar

from . import modules_under, python_modules, write_fixture_tree

if TYPE_CHECKING:
    from collections.abc import Iterable

UNIT = "tests/unit/"
HEAVY = frozenset(
    {
        "keyed_catalogue",
        "source_keyed_catalogues",
        "load_languages",
        "read_catalog",
        "get_variants",
        "get_variant_overrides_only",
        "get_application_defaults",
        "get_merged_applications",
        "get_lazy_applications",
        "get_merged_users",
        "get_merged_domains",
        "Templar",
        "DataLoader",
        "iter_project_files",
        "iter_project_files_with_content",
        "iter_non_ignored_files",
        "glob",
        "rglob",
    }
)
HEAVY_METHODS = frozenset({"render", "get_template", "from_string"})
_SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)


def _import_time(body: list[ast.stmt]) -> list[ast.AST]:
    """
    Args:
        body: the statements of a module or class body.

    Returns:
        The nodes that run when the module is imported: module and class
        statements, decorators and default values, without function bodies.
    """
    found: list[ast.AST] = []
    for node in body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            found.extend(node.decorator_list)
            found.extend(node.args.defaults)
            found.extend(default for default in node.args.kw_defaults if default)
            continue
        if isinstance(node, ast.ClassDef):
            found.extend(node.decorator_list)
            found.extend(_import_time(node.body))
            continue
        if (
            isinstance(node, ast.If)
            and isinstance(node.test, ast.Compare)
            and "__name__" in ast.unparse(node.test)
        ):
            continue
        found.append(node)
    return found


def _calls(node: ast.AST) -> list[ast.Call]:
    found: list[ast.Call] = []
    stack = [node]
    while stack:
        current = stack.pop()
        if isinstance(current, _SCOPES):
            continue
        if isinstance(current, ast.Call):
            found.append(current)
        stack.extend(ast.iter_child_nodes(current))
    return found


def _heavy(call: ast.Call) -> str:
    """
    Args:
        call: a call made at import time.

    Returns:
        The name of the heavy callable, or ``""`` for a light call.
    """
    func = call.func
    if isinstance(func, ast.Name):
        return func.id if func.id in HEAVY else ""
    if not isinstance(func, ast.Attribute):
        return ""
    if func.attr in HEAVY or func.attr in HEAVY_METHODS:
        return func.attr
    if func.attr == "walk" and ast.unparse(func.value) == "os":
        return "os.walk"
    return ""


def offenders(rel: str, tree: ast.Module) -> list[str]:
    """
    Args:
        rel: path of the module relative to the project root.
        tree: the parsed module.

    Returns:
        ``<rel>:<line> <callable>`` for every heavy call made at import time.
    """
    return sorted(
        f"{rel}:{call.lineno} {name}"
        for node in _import_time(tree.body)
        for call in _calls(node)
        if (name := _heavy(call))
    )


def unit_offenders(modules: Iterable[tuple[str, str, ast.Module]]) -> list[str]:
    """
    Args:
        modules: ``(path, text, tree)`` per Python file, as ``python_modules``
            returns them.

    Returns:
        Every heavy import-time call in a module under ``tests/unit/``.
    """
    return [
        hit
        for rel, _, tree in modules
        if rel.startswith(UNIT)
        for hit in offenders(rel, tree)
    ]


class TestUnitTestsImportLight(unittest.TestCase):
    def test_no_unit_test_module_does_heavy_work_at_import(self) -> None:
        found = unit_offenders(python_modules())
        self.assertEqual(
            found,
            [],
            f"{len(found)} heavy call(s) at import time of unit test modules:\n  "
            + "\n  ".join(sorted(found))
            + "\n\nMove the call into the test, setUpClass, or a functools.cache "
            "helper the tests call.",
        )


class TestImportTimeDetection(unittest.TestCase):
    FILES: ClassVar[dict[str, str]] = {
        "tests/unit/python/test_module_render.py": (
            "from utils.cache.applications import get_merged_applications\n"
            "APPS = get_merged_applications(variables={})\n"
        ),
        "tests/unit/python/test_class_body.py": (
            "class T:\n    CATALOGUE = keyed_catalogue(root, ctx, {}, root, 'core')\n"
        ),
        "tests/unit/python/test_decorator.py": (
            "@skipUnless(any(ROOT.rglob('*.php')), 'x')\nclass T:\n    pass\n"
        ),
        "tests/unit/python/test_template.py": (
            "TEXT = ENV.get_template('a.j2').render(name='x')\n"
        ),
        "tests/unit/python/test_os_walk.py": "import os\nFILES = list(os.walk('.'))\n",
        "tests/unit/python/test_light.py": (
            "import ast\n"
            "from tests.utils.ci.run_name import render\n"
            "TITLE = render({})\n"
            "NODES = list(ast.walk(ast.parse('x = 1')))\n"
        ),
        "tests/unit/python/test_deferred.py": (
            "import functools\n"
            "@functools.cache\n"
            "def apps():\n    return get_merged_applications(variables={})\n"
            "class T:\n"
            "    @classmethod\n"
            "    def setUpClass(cls):\n        cls.c = keyed_catalogue(1, 2, 3, 4, 5)\n"
            "    def test_x(self):\n        list(ROOT.rglob('*'))\n"
            "LAZY = lambda: get_variants()\n"
            "if __name__ == '__main__':\n    render()\n"
        ),
        "tests/lint/test_module_render.py": (
            "from utils.cache.applications import get_merged_applications\n"
            "APPS = get_merged_applications(variables={})\n"
        ),
    }

    def test_the_fixture_tree_flags_every_heavy_call_at_import(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            write_fixture_tree(Path(tmp), self.FILES)
            found = unit_offenders(modules_under(Path(tmp)))
        self.assertEqual(
            [
                "tests/unit/python/test_class_body.py:2 keyed_catalogue",
                "tests/unit/python/test_decorator.py:1 rglob",
                "tests/unit/python/test_module_render.py:2 get_merged_applications",
                "tests/unit/python/test_os_walk.py:2 os.walk",
                "tests/unit/python/test_template.py:1 get_template",
                "tests/unit/python/test_template.py:1 render",
            ],
            found,
        )


if __name__ == "__main__":
    unittest.main()
