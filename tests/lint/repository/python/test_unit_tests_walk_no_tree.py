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
ROOT = "root"
ROLES = "roles"
ROOT_NAMES = frozenset({"PROJECT_ROOT", "REPO_ROOT", "REPOSITORY_ROOT"})
RAW_WALKERS = frozenset({"glob", "rglob", "iterdir"})
CACHED_WALKERS = frozenset(
    {"iter_project_files", "iter_project_files_with_content", "iter_non_ignored_files"}
)
_NARROWERS = frozenset({"startswith", "is_relative_to"})
_PATH_WRAPPERS = frozenset({"str", "Path", "PurePath", "fspath"})
_PASS_THROUGH = frozenset({"sorted", "list", "tuple", "set", "frozenset", "map"})
# Exception: the walker's own unit test points the walker at a temporary root, so
# its calls walk no repository.
WALKER_TESTS = frozenset({"tests/unit/python/utils/cache/test_files.py"})


def _callee(call: ast.Call) -> str:
    func = call.func
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return ""


def _below(kind: str | None, segments: list[str]) -> str | None:
    """
    Args:
        kind: ``ROOT``, ``ROLES`` or ``None`` for the base directory.
        segments: the path segments appended to it.

    Returns:
        The kind of the joined path: the root, the directory of every role,
        or ``None`` for anything narrower.
    """
    if not segments:
        return kind
    if kind == ROOT and segments == [ROLES]:
        return ROLES
    return None


def _string_kind(node: ast.JoinedStr, rel: str, bound: dict[str, str]) -> str | None:
    first, *rest = node.values
    if not isinstance(first, ast.FormattedValue):
        return None
    text = ""
    for part in rest:
        if isinstance(part, ast.Constant):
            text += str(part.value)
        elif ast.unparse(part.value) == "os.sep":
            text += "/"
        else:
            return None
    return _below(_kind(first.value, rel, bound), [s for s in text.split("/") if s])


def _kind(node: ast.AST, rel: str, bound: dict[str, str]) -> str | None:
    """
    Args:
        node: an expression.
        rel: path of its module relative to the project root.
        bound: names already known to hold the root or the roles directory.

    Returns:
        ``ROOT`` when the expression is the project root, ``ROLES`` when it is
        the directory of every role, else ``None``.
    """
    if isinstance(node, ast.Name):
        return ROOT if node.id in ROOT_NAMES else bound.get(node.id)
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return ROLES if node.value.strip("./") == ROLES else None
    if (
        isinstance(node, ast.Subscript)
        and isinstance(node.value, ast.Attribute)
        and node.value.attr == "parents"
        and isinstance(node.slice, ast.Constant)
        and isinstance(node.slice.value, int)
        and "__file__" in ast.unparse(node.value)
    ):
        return ROOT if node.slice.value >= len(rel.split("/")) - 1 else None
    if (
        isinstance(node, ast.BinOp)
        and isinstance(node.op, ast.Div)
        and isinstance(node.right, ast.Constant)
    ):
        segments = str(node.right.value).strip("/").split("/")
        return _below(_kind(node.left, rel, bound), segments)
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "joinpath"
        and node.args
    ):
        if not all(isinstance(arg, ast.Constant) for arg in node.args):
            return None
        segments = [str(arg.value).strip("/") for arg in node.args]
        return _below(_kind(node.func.value, rel, bound), segments)
    if isinstance(node, ast.Call) and _callee(node) in _PATH_WRAPPERS:
        return _kind(node.args[0], rel, bound) if len(node.args) == 1 else None
    if isinstance(node, ast.JoinedStr) and node.values:
        return _string_kind(node, rel, bound)
    return None


def _bound(tree: ast.Module, rel: str) -> dict[str, str]:
    bound: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if alias.name in ROOT_NAMES and alias.asname:
                    bound[alias.asname] = ROOT
    changed = True
    while changed:
        changed = False
        for node in ast.walk(tree):
            if not isinstance(node, ast.Assign):
                continue
            kind = _kind(node.value, rel, bound)
            for target in node.targets:
                if kind and isinstance(target, ast.Name) and target.id not in bound:
                    bound[target.id] = kind
                    changed = True
    return bound


def _is_walked(node: ast.AST, targets: set[str]) -> bool:
    if isinstance(node, ast.Call) and _callee(node) in _PATH_WRAPPERS:
        return len(node.args) == 1 and _is_walked(node.args[0], targets)
    return isinstance(node, ast.Name) and node.id in targets


def _narrows(test: ast.AST, targets: set[str], rel: str, bound: dict[str, str]) -> bool:
    """
    Args:
        test: the condition that filters the walked paths.
        targets: the loop variables that hold a walked path.
        rel: path of the module relative to the project root.
        bound: names known to hold the root or the roles directory.

    Returns:
        Whether the condition keeps a walked path only when it starts with a
        prefix narrower than the root and ``roles/``.
    """
    return any(
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr in _NARROWERS
        and _is_walked(node.func.value, targets)
        and len(node.args) == 1
        and _kind(node.args[0], rel, bound) is None
        for node in ast.walk(test)
    )


def _narrowed(
    call: ast.Call, parents: dict[ast.AST, ast.AST], rel: str, bound: dict[str, str]
) -> bool:
    """
    Args:
        call: a call of a cached project walker.
        parents: the parent of every node of its module.
        rel: path of the module relative to the project root.
        bound: names known to hold the root or the roles directory.

    Returns:
        Whether the loop or comprehension that consumes the walk keeps only
        paths below one role or another directory narrower than ``roles/``.
    """
    node: ast.AST = call
    parent = parents.get(node)
    while isinstance(parent, ast.Call) and _callee(parent) in _PASS_THROUGH:
        node, parent = parent, parents.get(parent)
    if not isinstance(parent, (ast.comprehension, ast.For)) or parent.iter is not node:
        return False
    targets = {
        name.id for name in ast.walk(parent.target) if isinstance(name, ast.Name)
    }
    if isinstance(parent, ast.comprehension):
        return any(_narrows(test, targets, rel, bound) for test in parent.ifs)
    return any(
        isinstance(statement, ast.If) and _narrows(statement.test, targets, rel, bound)
        for statement in parent.body
    )


def offenders(rel: str, tree: ast.Module) -> list[str]:
    """
    Args:
        rel: path of the module relative to the project root.
        tree: the parsed module.

    Returns:
        ``<rel>:<line>`` for every walk over the root or across every role.
    """
    bound = _bound(tree, rel)
    parents = {
        child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)
    }
    found: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        name = _callee(node)
        raw = (
            isinstance(func, ast.Attribute)
            and name in RAW_WALKERS
            and _kind(func.value, rel, bound) is not None
        )
        raw = raw or (
            isinstance(func, ast.Attribute)
            and name == "walk"
            and ast.unparse(func.value) == "os"
            and bool(node.args)
            and _kind(node.args[0], rel, bound) is not None
        )
        cached = name in CACHED_WALKERS and not _narrowed(node, parents, rel, bound)
        if raw or cached:
            found.append(f"{rel}:{node.lineno}")
    return found


def unit_offenders(
    modules: Iterable[tuple[str, str, ast.Module]],
    allowed: frozenset[str] = WALKER_TESTS,
) -> list[str]:
    """
    Args:
        modules: ``(path, text, tree)`` per Python file, as ``python_modules``
            returns them.
        allowed: unit test files whose walker calls walk no repository.

    Returns:
        Every walk over the root or across every role in a module under
        ``tests/unit/``.
    """
    return sorted(
        hit
        for rel, _, tree in modules
        if rel.startswith(UNIT) and rel not in allowed
        for hit in offenders(rel, tree)
    )


class TestUnitTestsWalkNoTree(unittest.TestCase):
    def test_no_unit_test_walks_the_repository(self) -> None:
        found = unit_offenders(python_modules())
        self.assertEqual(
            found,
            [],
            f"{len(found)} repository-wide walk(s) in unit tests:\n  "
            + "\n  ".join(found)
            + "\n\nA check over every role or every file of a kind is a lint: "
            "move it to the mirrored path under tests/lint/. A unit test reads "
            "only the role or file it tests.",
        )


class TestUnitWalkDetection(unittest.TestCase):
    FILES: ClassVar[dict[str, str]] = {
        "tests/unit/python/roles/x/test_roles_glob.py": (
            "from . import PROJECT_ROOT\n"
            "files = (PROJECT_ROOT / 'roles').glob('*/tasks/main.yml')\n"
        ),
        "tests/unit/python/roles/x/test_alias_walk.py": (
            "import os\nfrom pathlib import Path\n"
            "HERE = Path(__file__).resolve().parents[5]\n"
            "ROLES = HERE / 'roles'\n"
            "for _ in os.walk(ROLES):\n    pass\n"
        ),
        "tests/unit/python/roles/x/test_every_role_prefix.py": (
            "import os\n"
            "from utils.cache.files import iter_project_files\n"
            "from . import PROJECT_ROOT\n"
            "ROLES = f\"{PROJECT_ROOT / 'roles'}{os.sep}\"\n"
            "files = [p for p in iter_project_files() if p.startswith(ROLES)]\n"
        ),
        "tests/unit/python/roles/x/test_role_names.py": (
            "from utils.cache.files import iter_project_files\n"
            "names = {r for p in iter_project_files() if (r := rel(p))"
            ".startswith('roles/') and r.split('/')[1].startswith(CUSTOM)}\n"
        ),
        "tests/unit/python/utils/test_project_files.py": (
            "from utils.cache.files import iter_project_files\n"
            "list(iter_project_files(extensions=('.py',)))\n"
        ),
        "tests/unit/python/roles/x/test_one_role.py": (
            "import os\n"
            "from utils.cache.files import iter_project_files\n"
            "from . import PROJECT_ROOT\n"
            "ROLE = PROJECT_ROOT / 'roles' / 'web-app-x'\n"
            "files = [\n"
            "    p for p in sorted(iter_project_files())\n"
            "    if p.startswith(f'{ROLE}{os.sep}')\n"
            "]\n"
            "for path in iter_project_files():\n"
            "    if not path.startswith(str(ROLE / 'tasks')):\n"
            "        continue\n"
            "names = [p.name for p in (ROLE / 'tasks').iterdir()]\n"
        ),
        "tests/unit/python/roles/x/test_own_fixture.py": (
            "from pathlib import Path\n"
            "files = (Path(__file__).parent / 'fixtures').glob('*.yml')\n"
        ),
        "tests/unit/python/utils/cache/test_files.py": (
            "from utils.cache.files import iter_project_files\n"
            "list(iter_project_files())\n"
        ),
        "tests/lint/roles/x/test_roles_glob.py": (
            "from . import PROJECT_ROOT\n"
            "files = (PROJECT_ROOT / 'roles').glob('*/tasks/main.yml')\n"
        ),
    }

    def test_the_fixture_tree_flags_every_repository_walk_in_unit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            write_fixture_tree(Path(tmp), self.FILES)
            found = unit_offenders(modules_under(Path(tmp)))
        self.assertEqual(
            [
                "tests/unit/python/roles/x/test_alias_walk.py:5",
                "tests/unit/python/roles/x/test_every_role_prefix.py:5",
                "tests/unit/python/roles/x/test_role_names.py:2",
                "tests/unit/python/roles/x/test_roles_glob.py:2",
                "tests/unit/python/utils/test_project_files.py:2",
            ],
            found,
        )


if __name__ == "__main__":
    unittest.main()
