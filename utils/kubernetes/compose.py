"""Read a role's rendered Compose files without a container engine.

Merges the Compose file with its overrides, resolves ``$`` interpolation and
parses env files the way ``docker stack deploy`` does, so a role that runs on
Swarm hands the Kubernetes backend the same values.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from utils.kubernetes.errors import RenderError

_INTERPOLATION = re.compile(
    r"\$(?:(?P<escaped>\$)"
    r"|\{(?P<braced>[A-Za-z_]\w*)(?:(?P<op>:?[-?])(?P<word>[^}]*))?\}"
    r"|(?P<plain>[A-Za-z_]\w*))"
)
_REPLACED_LISTS = frozenset({"command", "entrypoint", "test"})
_PAIR_LISTS = {"environment": "=", "labels": "=", "extra_hosts": ":"}


def interpolate(value: Any, variables: Mapping[str, str], where: str) -> Any:
    """
    Args:
        value: any node of the parsed Compose document.
        variables: the variables the Compose file may refer to.
        where: the location named in an error.

    Returns:
        The node with every ``$VAR`` resolved and every ``$$`` reduced to ``$``.

    Raises:
        RenderError: a variable without a fallback is not set.
    """
    if isinstance(value, Mapping):
        return {
            key: interpolate(item, variables, f"{where}.{key}")
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [interpolate(item, variables, where) for item in value]
    if not isinstance(value, str):
        return value

    def replace(match: re.Match[str]) -> str:
        if match["escaped"]:
            return "$"
        name = match["braced"] or match["plain"]
        operator = match["op"] or ""
        current = variables.get(name)
        if current is not None and (current or not operator.startswith(":")):
            return current
        if operator.endswith("-"):
            return match["word"]
        raise RenderError(f"{where}: variable {name} is not set")

    return _INTERPOLATION.sub(replace, value)


def pairs(value: Any, separator: str, where: str) -> dict[str, Any]:
    """
    Args:
        value: the mapping or the list form of a Compose key/value block.
        separator: what divides key and value in the list form.
        where: the location named in an error.

    Returns:
        The block as a mapping.
    """
    if value is None:
        return {}
    if isinstance(value, Mapping):
        return dict(value)
    result: dict[str, Any] = {}
    for item in value:
        key, found, text = str(item).partition(separator)
        if not found:
            raise RenderError(f"{where}: {key!r} carries no value")
        result[key] = text
    return result


def _target(mount: Any) -> str:
    if isinstance(mount, Mapping):
        return str(mount["target"])
    source, _, rest = str(mount).partition(":")
    return rest.partition(":")[0] or source


def merge(base: Any, override: Any, key: str = "") -> Any:
    """
    Args:
        base: a node of the Compose file.
        override: the same node of an override file.
        key: the name of the node.

    Returns:
        The node as Compose merges it: mappings key by key, lists appended,
        ``command``, ``entrypoint`` and the ``test`` of a health check
        replaced, a mount replacing the one on the same target.

    Raises:
        RenderError: one file writes the node as a list and the other one in
            another form.
    """
    if key in _PAIR_LISTS and base is not None and override is not None:
        separator = _PAIR_LISTS[key]
        return {**pairs(base, separator, key), **pairs(override, separator, key)}
    if isinstance(base, Mapping) and isinstance(override, Mapping):
        merged = dict(base)
        for name, item in override.items():
            merged[name] = merge(base[name], item, name) if name in base else item
        return merged
    if key == "volumes" and isinstance(base, list) and isinstance(override, list):
        return list({_target(item): item for item in [*base, *override]}.values())
    if key in _REPLACED_LISTS or base is None or override is None:
        return override
    if isinstance(base, list) != isinstance(override, list):
        raise RenderError(
            f"key {key!r}: one Compose file writes a list and its override does "
            "not; write both the same way"
        )
    if isinstance(base, list):
        return [*base, *(item for item in override if item not in base)]
    return override


def parse_env_file(content: str, where: str) -> dict[str, str]:
    """
    Args:
        content: the text of a rendered env file.
        where: the path named in an error.

    Returns:
        The variables. Quotes stay part of the value, as on Swarm.
    """
    result: dict[str, str] = {}
    for number, line in enumerate(content.splitlines(), 1):
        stripped = line.lstrip()
        if not stripped or stripped.startswith("#"):
            continue
        key, found, value = stripped.partition("=")
        if not found or not key.strip():
            raise RenderError(f"{where}:{number}: the line is no KEY=VALUE pair")
        result[key.strip()] = value
    return result
