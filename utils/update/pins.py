"""Locate a declared pin inside the file that carries it.

A pin lives either in the block of its entity in ``meta/services.yml`` or in a
``meta/addons/<id>.yml``. A key names it by its path below that block, with a
dot between two levels and the index of a list item as a level of its own:
``upstream.version`` or ``upgrade.bridges.0.version``. The updater rewrites
only the line of the pin: re-emitting the YAML would reformat every other line
of the file.
"""

from __future__ import annotations

import functools
import re
from typing import TYPE_CHECKING

import yaml

if TYPE_CHECKING:
    from collections.abc import Iterator, Sequence

UPDATE_KEY = "update"
_SEPARATOR = "."


def value_at(config: object, key: str) -> object | None:
    """Return the value *key* names, ``None`` when nothing stands there.

    Args:
        config: mapping that carries the pin.
        key: path of the pin below *config*.
    """
    node = config
    for name in key.split(_SEPARATOR):
        if isinstance(node, dict):
            node = node.get(name)
        elif isinstance(node, list) and name.isdigit() and int(name) < len(node):
            node = node[int(name)]
        else:
            return None
    return node


def holder_of(config: object, key: str) -> tuple[object, str]:
    """Return the mapping that holds the pin and the pin's name in it.

    Args:
        config: mapping that carries the pin.
        key: path of the pin below *config*.
    """
    parent, _, name = key.rpartition(_SEPARATOR)
    return (value_at(config, parent) if parent else config), name


def scalars(node: object, path: tuple[str, ...] = ()) -> Iterator[tuple[str, object]]:
    """Yield ``(key, value)`` of every scalar below *node*, at any depth.

    Args:
        node: a mapping, a list or a scalar; the ``update:`` blocks inside are
            left out.
        path: levels above *node*.
    """
    if isinstance(node, dict):
        for name, value in node.items():
            if name == UPDATE_KEY and isinstance(value, (dict, list)):
                continue
            yield from scalars(value, (*path, str(name)))
    elif isinstance(node, list):
        for index, item in enumerate(node):
            yield from scalars(item, (*path, str(index)))
    else:
        yield _SEPARATOR.join(path), node


@functools.lru_cache(maxsize=1)
def _root(text: str) -> yaml.Node | None:
    return yaml.compose(text, Loader=yaml.SafeLoader)


def _child(node: yaml.Node | None, name: str) -> tuple[int, yaml.Node] | None:
    if isinstance(node, yaml.MappingNode):
        return next(
            (
                (key.start_mark.line, value)
                for key, value in node.value
                if key.value == name
            ),
            None,
        )
    if isinstance(node, yaml.SequenceNode) and name.isdigit():
        items = node.value[int(name) : int(name) + 1]
        return (items[0].start_mark.line, items[0]) if items else None
    return None


def _line_of(lines: Sequence[str], path: Sequence[str]) -> int | None:
    node = _root("\n".join(line.rstrip("\n") for line in lines))
    number = None
    for name in path:
        found = _child(node, name)
        if found is None:
            return None
        number, node = found
    return None if number is None else number + 1


def key_line(lines: Sequence[str], entity: str, key: str) -> int | None:
    """Return the 1-indexed line of ``key`` inside the block of ``entity``.

    Args:
        lines: lines of the file that carries the pin.
        entity: top-level key whose block holds the pin.
        key: path of the pin below the block.
    """
    return _line_of(lines, (entity, *key.split(_SEPARATOR)))


def addon_line(lines: Sequence[str], key: str) -> int | None:
    """Return the 1-indexed line of ``key`` in an addon file.

    Args:
        lines: lines of the file that carries the pin.
        key: path of the pin below the root of the file.
    """
    return _line_of(lines, key.split(_SEPARATOR))


def archive_index(lines: list[str]) -> int | None:
    """Return the 0-indexed line of ``config.archive`` in an addon file.

    Args:
        lines: lines of the file that carries the pin.
    """
    for index, line in enumerate(lines):
        if re.match(r"^\s+archive\s*:", line):
            return index
    return None


def names_version(text: str, version: str) -> bool:
    """Report whether *text* carries *version* and not merely a longer one.

    Args:
        text: text to search.
        version: the pinned version, with or without a leading ``v``.
    """
    return re.search(_version_pattern(version), text) is not None


def _version_pattern(version: str) -> str:
    return rf"(?<![\d.])(v?){re.escape(version.removeprefix('v'))}(?!\.?\d)"


def bump_archive(line: str, current: str, latest: str) -> str:
    """Return the archive line with every occurrence of the pinned version moved.

    Args:
        line: the ``archive`` line of an addon.
        current: the pinned version, with or without a leading ``v``.
        latest: the version it moves to.

    Returns:
        The line with each occurrence of ``current`` replaced by ``latest``,
        each keeping its own ``v`` prefix or lack of one.
    """
    new = latest.removeprefix("v")
    return re.sub(
        _version_pattern(current),
        lambda found: found[1] + new,
        line,
    )
