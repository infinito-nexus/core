from __future__ import annotations

import re
from collections.abc import Iterator, Mapping
from typing import TYPE_CHECKING

from utils.cache.yaml import load_yaml_any
from utils.roles.entity.name import entity_name

if TYPE_CHECKING:
    from pathlib import Path

CUSTOM_RULES = range(100_000, 120_001)

_NAMED_RULE = re.compile(
    r"(?<![a-z])(?:rules?(?:[\s_-]?ids?|[\s_-]numbers?)?|sids?)"
    r"[\s:#=]{1,3}(\d{3,6})\b(?!-\d)",
    re.IGNORECASE,
)
_SIX_DIGITS = re.compile(r"\b\d{6}\b")
_WORD = re.compile(r"[a-z]+")
_WAZUH_WORDS = frozenset({"monitoring", "wazuh"})
_RULE_WORDS = _WAZUH_WORDS | {"rule", "rules", "sid", "sids"}


def _entries(
    node: object, keys: tuple[str, ...]
) -> Iterator[tuple[tuple[str, ...], object]]:
    if isinstance(node, Mapping):
        for key, value in node.items():
            yield keys, key
            yield from _entries(value, (*keys, str(key)))
    elif isinstance(node, list):
        for value in node:
            yield from _entries(value, keys)
    else:
        yield keys, node


def _rule_number(keys: tuple[str, ...], entry: object) -> str | None:
    words = set(_WORD.findall(f"{' '.join(keys)} {entry}".lower()))
    if words & _WAZUH_WORDS:
        named = _NAMED_RULE.search(f"{'_'.join(keys[-2:])}: {entry}")
        if named:
            return named[1]
    if words & _RULE_WORDS:
        for number in _SIX_DIGITS.findall(str(entry)):
            if int(number) in CUSTOM_RULES:
                return number
    return None


def rule_number_errors(roles_dir: Path) -> list[str]:
    """
    Args:
        roles_dir: the ``roles/`` directory of a checkout.

    Returns:
        One line per key or value in the metadata of a role that holds a rule
        number. A number that is called a rule counts where the keys above it or
        the text name ``monitoring`` or ``wazuh``. A number of
        :data:`CUSTOM_RULES` counts there and where they name a rule. The entity
        name of the role is no such key.
    """
    errors = []
    for path in sorted(roles_dir.glob("*/meta/**/*.yml")):
        name = path.relative_to(roles_dir)
        entity = entity_name(name.parts[0])
        for keys, entry in _entries(load_yaml_any(str(path)), ()):
            number = _rule_number(keys[1:] if keys[:1] == (entity,) else keys, entry)
            if number is not None:
                errors.append(
                    f"{name.as_posix()}: {'.'.join(keys)!r} holds the rule number {number}"
                )
    return errors
