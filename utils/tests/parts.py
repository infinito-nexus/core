"""
Usage:
  python -m utils.tests.parts <suite> <number>/<count>

Env:
  INFINITO_TEST_PATTERN  file name pattern of a test file

Output:
  The test files of that part, one per line.
"""

from __future__ import annotations

import os
import sys
from typing import TYPE_CHECKING

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from pathlib import Path

FILE_META_TEST_PARTS = "meta/test_parts.yml"


def suite_files(root: Path, suite: str, pattern: str) -> list[str]:
    """
    Args:
        root: the checkout to search.
        suite: a directory name below ``tests/``.
        pattern: the file name pattern of a test file.

    Returns:
        The suite's test files, its role-local ones included, sorted and
        relative to ``root``.
    """
    folders = [
        root / "tests" / suite,
        *root.glob(f"roles/*/tests/{suite}/python"),
    ]
    return sorted(
        path.relative_to(root).as_posix()
        for folder in folders
        for path in folder.rglob(pattern)
    )


def deal(
    files: Sequence[str], seconds: Mapping[str, float], other: float, count: int
) -> list[list[str]]:
    """
    Args:
        files: the test files to split.
        seconds: how long the slow ones take.
        other: seconds a file counts that ``seconds`` does not name.
        count: the number of parts.

    Returns:
        ``count`` lists that hold every file exactly once. The slowest files
        are dealt first, each to the part with the least to do.
    """
    weight = {**dict.fromkeys(files, other), **seconds}
    parts: list[list[str]] = [[] for _ in range(count)]
    loads = [0.0] * count
    for file in sorted(files, key=lambda file: (-weight[file], file)):
        lightest = loads.index(min(loads))
        parts[lightest].append(file)
        loads[lightest] += weight[file]
    return parts


def part_files(root: Path, suite: str, part: str, pattern: str) -> list[str]:
    """
    Args:
        root: the checkout to search.
        suite: a directory name below ``tests/``.
        part: ``<number>/<count>``, the first part being ``1/<count>``.
        pattern: the file name pattern of a test file.

    Returns:
        The test files of that part, sorted.

    Raises:
        SystemExit: ``part`` names no part, or one without a file.
    """
    number, _, count = part.partition("/")
    if not (
        number.isdecimal() and count.isdecimal() and 1 <= int(number) <= int(count)
    ):
        raise SystemExit(f"test_part must read <number>/<count>, got {part!r}")
    slow = load_yaml_any(str(root / FILE_META_TEST_PARTS))[suite]
    files = deal(
        suite_files(root, suite, pattern),
        slow["files"],
        slow["other"],
        int(count),
    )[int(number) - 1]
    if not files:
        raise SystemExit(f"part {part} of the {suite} suite holds no test file")
    return sorted(files)


def main() -> None:
    suite, part = sys.argv[1:]
    pattern = os.environ["INFINITO_TEST_PATTERN"]
    print("\n".join(part_files(PROJECT_ROOT, suite, part, pattern)))


if __name__ == "__main__":
    main()
