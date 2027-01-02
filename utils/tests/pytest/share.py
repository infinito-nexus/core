"""Pytest plugin that runs one share of a suite, so several machines split it."""

from __future__ import annotations

import re
import zlib
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from _pytest.config import Config
    from _pytest.config.argparsing import Parser
    from _pytest.nodes import Item


def parsed(share: str) -> tuple[int, int]:
    """
    Args:
        share: the share as ``<number>/<count>``, counted from one.

    Returns:
        The number and the count.

    Raises:
        pytest.UsageError: the text names no share of a suite.
    """
    found = re.fullmatch(r"([1-9][0-9]*)/([1-9][0-9]*)", share)
    if found is None or int(found[1]) > int(found[2]):
        raise pytest.UsageError(
            f"--share {share!r} names no share; write for example 1/3, 2/3 or 3/3"
        )
    return int(found[1]), int(found[2])


def share_of(nodeid: str, count: int) -> int:
    """
    Args:
        nodeid: the node id of a collected item.
        count: how many shares the suite is split into.

    Returns:
        The share the item's file belongs to, the same on every machine.
    """
    return zlib.crc32(nodeid.partition("::")[0].encode()) % count + 1


def pytest_addoption(parser: Parser) -> None:
    parser.addoption(
        "--share",
        metavar="NUMBER/COUNT",
        help="run only the files of this share of the suite, for example 1/3",
    )


def pytest_collection_modifyitems(config: Config, items: list[Item]) -> None:
    share = config.getoption("--share")
    if not share:
        return
    number, count = parsed(share)
    others = [item for item in items if share_of(item.nodeid, count) != number]
    items[:] = [item for item in items if share_of(item.nodeid, count) == number]
    config.hook.pytest_deselected(items=others)
