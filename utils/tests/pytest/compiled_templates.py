"""Pytest plugin that compiles each Ansible template once per test process."""

from __future__ import annotations

import sys
from contextvars import ContextVar
from typing import TYPE_CHECKING, Any

from jinja2 import nodes
from jinja2.utils import _PassArg

if TYPE_CHECKING:
    from collections.abc import Iterable
    from types import CodeType, ModuleType

    from jinja2.environment import Environment

TEMPLATING = "ansible._internal._templating._jinja_bits"
RUN_TIME_ONLY = frozenset(
    {
        "auto_reload",
        "binop_table",
        "bytecode_cache",
        "cache",
        "extensions",
        "filters",
        "globals",
        "linked_to",
        "loader",
        "overlayed",
        "policies",
        "tests",
        "undefined",
        "unop_table",
    }
)
COMPILE_TIME_EVALUATION = (nodes.EvalContextModifier, nodes.ScopedEvalContextModifier)

Plugin = tuple[str, str]
Answer = tuple[bool, Any]

_parsed: ContextVar[list[nodes.Template] | None] = ContextVar("_parsed", default=None)


def plugins_of(tree: nodes.Template) -> frozenset[Plugin] | None:
    """
    Args:
        tree: a parsed template.

    Returns:
        ``(mapping of the environment, name)`` of every filter and test the
        template names, ``None`` when compiling it evaluates an expression.
    """
    if tree.find(COMPILE_TIME_EVALUATION) is not None:
        return None
    return frozenset(
        ("filters" if isinstance(node, nodes.Filter) else "tests", node.name)
        for node in tree.find_all((nodes.Filter, nodes.Test))
    )


def answers(
    environment: Environment, plugins: Iterable[Plugin]
) -> dict[Plugin, Answer]:
    """
    Args:
        environment: the environment a template is compiled in.
        plugins: what :func:`plugins_of` returned for the template.

    Returns:
        What the code generator learns about each plugin: whether it exists
        and which argument Jinja has to pass to it.
    """
    found = {}
    for kind, name in plugins:
        plugin = getattr(environment, kind).get(name)
        found[kind, name] = (plugin is None, _PassArg.from_obj(plugin))
    return found


def settings(environment: Environment) -> tuple:
    """
    Args:
        environment: the environment a template is compiled in.

    Returns:
        Its class and every attribute it holds, except those the compiler
        never reads. An attribute this module does not know is part of it.
    """
    return type(environment), tuple(
        item for item in vars(environment).items() if item[0] not in RUN_TIME_ONLY
    )


def install(templating: ModuleType) -> None:
    """Let the environment class of *templating* remember its code objects.

    Args:
        templating: Ansible's module with ``AnsibleEnvironment``.
    """
    environment_class = templating.AnsibleEnvironment
    compile_anew = environment_class.compile
    generate = environment_class._generate
    memo: dict[tuple, tuple[CodeType, dict[Plugin, Answer]]] = {}

    def _generate(self: Environment, source: nodes.Template, *args, **kwargs) -> str:
        parsed = _parsed.get()
        if parsed is not None:
            parsed.append(source)
        return generate(self, source, *args, **kwargs)

    def compile_once(
        self: Environment,
        source: str | nodes.Template,
        name: str | None = None,
        filename: str | None = None,
        raw: bool = False,
        defer_init: bool = False,
    ) -> str | CodeType:
        if (
            raw
            or self.extensions
            or not isinstance(source, str)
            or templating._CompileStateSmugglingCtx.current(optional=True)
        ):
            return compile_anew(self, source, name, filename, raw, defer_init)
        context = templating._TemplateCompileContext.current(optional=True)
        key = (
            str.__str__(source),
            name,
            filename,
            defer_init,
            settings(self),
            context is not None and context.escape_backslashes,
            templating._TemplateConfig.allow_embedded_templates,
        )
        try:
            known = memo.get(key)
        except TypeError:
            return compile_anew(self, source, name, filename, raw, defer_init)
        if known is not None and answers(self, known[1]) == known[1]:
            return known[0]
        parsed: list[nodes.Template] = []
        token = _parsed.set(parsed)
        try:
            code = compile_anew(self, source, name, filename, raw, defer_init)
        finally:
            _parsed.reset(token)
        plugins = plugins_of(parsed[0])
        if plugins is not None:
            memo[key] = (code, answers(self, plugins))
        return code

    compile_once.compile_anew = compile_anew
    environment_class._generate = _generate
    environment_class.compile = compile_once
    environment_class.compiled_once = True


def pytest_runtest_setup() -> None:
    templating = sys.modules.get(TEMPLATING)
    if templating is not None and not hasattr(
        templating.AnsibleEnvironment, "compiled_once"
    ):
        install(templating)
