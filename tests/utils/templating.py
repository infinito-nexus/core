"""Templates and lookup results as ansible-core hands them to Jinja."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any
from unittest import mock

import plugins.lookup.bind_any as bind_any_plugin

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
