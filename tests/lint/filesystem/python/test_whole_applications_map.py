"""A plugin that asks the ``applications`` lookup for the whole map says why."""

from __future__ import annotations

import ast
import textwrap
import unittest
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

from utils.cache.files import iter_project_files, read_text

from . import PROJECT_ROOT

if TYPE_CHECKING:
    from collections.abc import Callable

MAP = "applications"
MERGE = "get_merged_applications"
REASON = "every_role"
FORMS = (
    "one application: run([application_id, default], variables=...)\n"
    "  applications by name: run([], variables=..., lazy=True)\n"
    '  a few keys of every role: run([], variables=..., paths=(("services",),))\n'
    f'  whole applications of every role: run([], variables=..., {REASON}="<why>")'
)


class Finding(NamedTuple):
    line: int
    problem: str


def _called(node: ast.AST) -> str:
    """
    Args:
        node: any node.

    Returns:
        The last part of the name a call calls, ``""`` for any other node.
    """
    if not isinstance(node, ast.Call):
        return ""
    if isinstance(node.func, ast.Attribute):
        return node.func.attr
    return node.func.id if isinstance(node.func, ast.Name) else ""


def _loads_plugin(node: ast.AST) -> bool:
    return _called(node) == "get" and any(
        keyword.arg in ("loader", "templar") for keyword in node.keywords
    )


def _names_the_map(node: ast.Call) -> bool:
    return bool(
        node.args
        and isinstance(node.args[0], ast.Constant)
        and node.args[0].value == MAP
    )


def _helpers(tree: ast.Module) -> dict[str, bool]:
    """
    Args:
        tree: a parsed module.

    Returns:
        Every function that runs the lookup its caller names, with whether it
        takes the terms as ``*args``.
    """
    return {
        function.name: function.args.vararg is not None
        for function in ast.walk(tree)
        if isinstance(function, ast.FunctionDef)
        and any(
            _loads_plugin(node)
            and node.args
            and isinstance(node.args[0], ast.Name)
            and node.args[0].id in {argument.arg for argument in function.args.args}
            for node in ast.walk(function)
        )
    }


def _loads_map(node: ast.AST) -> bool:
    return _loads_plugin(node) and _names_the_map(node)


def _assigned_to(tree: ast.AST, wanted: Callable[[ast.expr], bool]) -> set[str]:
    """
    Args:
        tree: a module or a function.
        wanted: tells the values to look for.

    Returns:
        The names *tree* assigns such a value to.
    """
    return {
        target.id
        for node in ast.walk(tree)
        if isinstance(node, ast.Assign) and wanted(node.value)
        for target in node.targets
        if isinstance(target, ast.Name)
    }


def _terms(
    node: ast.AST, helpers: dict[str, bool], plugins: set[str]
) -> list[ast.expr] | None:
    """
    Args:
        node: any node of a module.
        helpers: the functions `_helpers` found in the module.
        plugins: the names that hold the ``applications`` lookup there.

    Returns:
        The terms the node runs that lookup with, ``None`` when it does not.
    """
    name = _called(node)
    if name == "run" and isinstance(node.func, ast.Attribute):
        plugin = node.func.value
        held = isinstance(plugin, ast.Name) and plugin.id in plugins
        return node.args[:1] if held or _loads_map(plugin) else None
    if name in helpers and _names_the_map(node):
        return None if helpers[name] and node.args[1:] else node.args[1:]
    if name == MERGE and any(keyword.arg == "templar" for keyword in node.keywords):
        return []
    return None


def _whole_map_calls(tree: ast.Module) -> list[ast.Call]:
    """
    Args:
        tree: a parsed module.

    Returns:
        Every call that asks for the map without naming an application.
    """
    helpers = _helpers(tree)
    plugins = _assigned_to(tree, _loads_map)
    return [
        node
        for node in ast.walk(tree)
        if (terms := _terms(node, helpers, plugins)) is not None
        and not any(isinstance(term, ast.List) and term.elts for term in terms)
    ]


def _asked_by_name(function: ast.FunctionDef) -> set[int]:
    """
    Args:
        function: any function.

    Returns:
        The ids of the nodes it subscripts, tests for membership or asks ``get``.
    """
    asked: set[int] = set()
    for node in ast.walk(function):
        if isinstance(node, ast.Subscript):
            asked.add(id(node.value))
        elif _called(node) == "get" and isinstance(node.func, ast.Attribute):
            asked.add(id(node.func.value))
        elif isinstance(node, ast.Compare):
            asked.update(
                id(right)
                for operator, right in zip(node.ops, node.comparators, strict=True)
                if isinstance(operator, (ast.In, ast.NotIn))
            )
    return asked


def _reads_by_name_only(tree: ast.Module, call: ast.Call) -> bool:
    """
    Args:
        tree: the module the call stands in.
        call: a call that asks for the map.

    Returns:
        True when the call is assigned to a name that its function only
        subscripts, tests for membership or asks ``get``.
    """
    functions = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef) and call in ast.walk(node)
    ]
    if not functions:
        return False
    function = min(functions, key=lambda node: len(list(ast.walk(node))))
    names = _assigned_to(
        function,
        lambda value: (
            value is call or (isinstance(value, ast.Subscript) and value.value is call)
        ),
    )
    reads = [
        id(node)
        for node in ast.walk(function)
        if isinstance(node, ast.Name)
        and isinstance(node.ctx, ast.Load)
        and node.id in names
    ]
    return bool(reads) and _asked_by_name(function).issuperset(reads)


def findings_in(source: str) -> list[Finding]:
    """
    Args:
        source: the text of a Python module.

    Returns:
        The calls that render every application without need or without a
        reason, in line order.
    """
    tree = ast.parse(source)
    found: list[Finding] = []
    for call in _whole_map_calls(tree):
        options = {keyword.arg: keyword.value for keyword in call.keywords}
        given = {
            name: value.value if isinstance(value, ast.Constant) else value
            for name, value in options.items()
        }
        if True in (given.get("lazy"), given.get("carrier")):
            continue
        if given.get("paths") is not None:
            continue
        reason = given.get(REASON)
        if not isinstance(reason, str) or not reason.strip():
            found.append(Finding(call.lineno, "renders every application of all roles"))
        elif _reads_by_name_only(tree, call):
            found.append(
                Finding(call.lineno, f"states {REASON}= but reads applications by name")
            )
    return sorted(found)


class TestWholeApplicationsMap(unittest.TestCase):
    def test_every_whole_map_states_its_reason(self) -> None:
        problems = []
        for name in iter_project_files(extensions=(".py",), exclude_tests=True):
            source = read_text(name)
            if MAP not in source:
                continue
            path = Path(name).relative_to(PROJECT_ROOT).as_posix()
            problems.extend(
                f"{path}:{found.line}: {found.problem}" for found in findings_in(source)
            )
        self.assertFalse(
            problems,
            "\n" + "\n".join(problems) + "\nWrite what the plugin reads:\n  " + FORMS,
        )


class TestFindings(unittest.TestCase):
    LOADER = 'lookup_loader.get("applications", loader=loader, templar=templar)'
    HELPER = """
        def _sub(name, terms, variables, **kwargs):
            return lookup_loader.get(name, loader=None).run(terms, **kwargs)[0]

        def _run(name, *terms, **kwargs):
            return lookup_loader.get(name, loader=None).run(list(terms), **kwargs)[0]
    """

    def _lines(self, body: str) -> list[int]:
        return [found.line for found in findings_in(textwrap.dedent(body))]

    def test_a_whole_map_without_a_reason_is_found(self) -> None:
        for call in (
            f"{self.LOADER}.run([], variables=v)[0]",
            f"{self.LOADER}.run([], variables=v, lazy=False)[0]",
            f"{self.LOADER}.run([], variables=v, paths=None)[0]",
            f"{self.LOADER}.run([], variables=v, every_role=' ')[0]",
            f"{self.LOADER}.run([], variables=v, every_role=why)[0]",
            "get_merged_applications(variables=v, templar=templar)",
        ):
            with self.subTest(call=call):
                self.assertEqual([1], self._lines(call))

    def test_a_named_read_passes(self) -> None:
        for call in (
            f"{self.LOADER}.run([app, None], variables=v)[0]",
            f"{self.LOADER}.run([], variables=v, lazy=True)[0]",
            f"{self.LOADER}.run([], variables=v, paths=paths)[0]",
            f"{self.LOADER}.run([], variables=v, carrier=True)[0]",
            f"{self.LOADER}.run([], variables=v, every_role='walks all')[0]",
            "get_merged_applications(variables=v, templar=templar, paths=paths)",
            "get_merged_applications(roles_dir=roles)",
            "variables.get('applications')",
            "lookup_loader.get('users', loader=loader).run([], variables=v)",
        ):
            with self.subTest(call=call):
                self.assertEqual([], self._lines(call))

    def test_a_plugin_kept_under_a_name_is_followed(self) -> None:
        source = f"""\
            plugin = {self.LOADER}
            plugin.run([], variables=v)
            plugin.run([app], variables=v)
            other.run([], variables=v)
        """
        self.assertEqual([2], self._lines(source))

    def test_a_helper_that_runs_the_lookup_its_caller_names_is_followed(self) -> None:
        head = textwrap.dedent(self.HELPER)
        first = len(head.splitlines()) + 1
        calls = (
            "self._sub('applications', [], v)",
            "_run('applications')",
            "self._sub('applications', [app], v)",
            "_run('applications', app)",
            "self._sub('applications', [], v, lazy=True)",
            "self._sub('users', [], v)",
        )
        self.assertEqual([first, first + 1], self._lines(head + "\n".join(calls)))

    def test_a_reason_for_named_reads_is_found(self) -> None:
        source = """\
            def run(app):
                applications = {loader}.run([], every_role="walks all")[0]
                if app not in applications:
                    return None
                return {use}
        """
        for use, expected in (
            ("applications[app]", [2]),
            ("applications.get(app)", [2]),
            ("applications.items()", []),
            ("registry(applications)", []),
            ("[a for a in applications]", []),
        ):
            with self.subTest(use=use):
                body = source.format(loader=self.LOADER, use=use)
                self.assertEqual(expected, self._lines(body))


if __name__ == "__main__":
    unittest.main()
