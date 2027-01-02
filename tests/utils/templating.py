"""Templates and lookup results as ansible-core hands them to Jinja."""

from __future__ import annotations

from collections import defaultdict
from typing import TYPE_CHECKING, Any
from unittest import mock

from jinja2 import (
    ChainableUndefined,
    Environment,
    FunctionLoader,
    select_autoescape,
)

import plugins.lookup.bind_any as bind_any_plugin
from utils.cache.files import PROJECT_ROOT, read_text

if TYPE_CHECKING:
    from collections.abc import Callable


def bind_any(dual: bool) -> Callable[..., list[str]]:
    """The ``bind_any`` plugin for a role network of one stack.

    Args:
        dual: whether the role network is dual-stack.

    Returns:
        A callable taking the lookup's terms and options and returning the
        plugin's result list, as ``query()`` hands it to a template.
    """

    def run(*terms: Any, **options: Any) -> list[str]:
        with (
            mock.patch.object(bind_any_plugin, "build_context"),
            mock.patch.object(
                bind_any_plugin,
                "context_subnet6",
                return_value="fd00:0:0:1::/64" if dual else "",
            ),
        ):
            return bind_any_plugin.LookupModule().run(
                list(terms), variables={}, **options
            )

    return run


def as_lookup(values: list[Any]) -> Any:
    """The value ``lookup()`` hands a template for a plugin's result list.

    ansible-core munges the list unless the caller passes ``wantlist=True`` or
    calls ``query()``, so a stub that returns the list itself hides a template
    that iterates a joined string.

    Args:
        values: what the plugin's ``run`` returned.

    Returns:
        An empty list unchanged, the only element of a one-element list,
        several strings joined with commas, and any other list unchanged.
    """
    if len(values) == 1:
        return values[0]
    if values and all(isinstance(value, str) for value in values):
        return ",".join(values)
    return values


def render_binds(
    role: str,
    template: str,
    dual: bool,
    filters: dict[str, Callable[..., Any]] | None = None,
    **variables: Any,
) -> str:
    """A role template rendered for its bind addresses alone.

    Includes and every lookup other than ``bind_any`` render empty, and so does
    each variable the caller leaves out, so a test names only what its
    assertion reads.

    Args:
        role: the role's directory name, also its ``application_id``.
        template: the template's path below the role's ``templates`` directory.
        dual: whether the role network is dual-stack.
        filters: the filters the template needs beyond the stubbed ones.
        variables: the template variables the assertion depends on.

    Returns:
        The rendered template.
    """
    env = Environment(
        autoescape=select_autoescape(default_for_string=False),
        keep_trailing_newline=True,
        loader=FunctionLoader(lambda _name: ""),
        lstrip_blocks=True,
        trim_blocks=True,
        undefined=ChainableUndefined,
    )
    env.filters.update(dict.fromkeys(("bool", "dotenv_quote", "to_json"), str))
    env.filters.update(filters or {})
    plugins: defaultdict[str, Callable[..., list[str]]] = defaultdict(
        lambda: lambda *_terms, **_options: [""], bind_any=bind_any(dual)
    )
    env.globals["query"] = lambda name, *terms, **options: plugins[name](
        *terms, **options
    )
    env.globals["lookup"] = lambda name, *terms, **options: as_lookup(
        plugins[name](*terms, **options)
    )
    source = read_text(str(PROJECT_ROOT / "roles" / role / "templates" / template))
    return env.from_string(source).render(application_id=role, **variables)


def yaml_expression(text: str) -> str:
    """A YAML-sourced expression as ansible-core lexes it.

    ansible-core doubles the backslashes of string constants inside ``{{ }}``
    of a template that comes from YAML, so ``'\\1'`` in a double-quoted value
    stays a backreference where plain Jinja reads the octal escape ``\\x01``.

    Args:
        text: a vars value whose backslashes all sit in expression string
            constants, after YAML's own unescaping.

    Returns:
        ``text`` with every backslash doubled.
    """
    return text.replace("\\", "\\\\")
